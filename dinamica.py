"""Pilotagem e dinamica do carro (v0.16): toques, roda travando, patinada, saida de pista,
ABS/controle de tracao, embreagem, cambio, largada, forcas G, suspensao e vento.

O jogo nao informa mais a aderencia do pneu (mTyreGrip e mTyreSlipSpeed estao obsoletos), entao
travada e patinada saem da comparacao entre a rotacao de cada roda e a velocidade do carro. O tamanho
do pneu e aprendido andando em reta.

Roda dentro do lock da Telemetria.
"""
import math
from collections import deque

import ams2_shm as shm

TREINO, QUALI, CORRIDA = 1, 3, 5
NAO_LARGOU, CORRENDO = 1, 2
RODAS = ["DE", "DD", "TE", "TD"]
G = 9.81
# grama, brita, areia, terra (enum TERRAIN_* do SharedMemory.h)
FORA = {6, 7, 8, 9, 15, 16, 17, 18, 22, 24, 27, 28, 42, 43}
ESCAPE = {46}
CAR_TCS = 1 << 6
N_TRECHOS = 24


def _mediana(v):
    v = sorted(v)
    return v[len(v) // 2] if v else None


def _na_corrida(d):
    """Falso so quando e corrida e ela nao esta valendo (em treino o estado nao importa)."""
    return d.mSessionState != CORRIDA or d.mRaceState == CORRENDO


def _nova_volta():
    return {"trav": [], "pat": [], "fora": [], "contra": [], "abs": 0.0, "freando": 0.0, "tcs": 0.0,
            "acelerando": 0.0, "tempo": 0.0, "limitador": 0.0, "limitador_ultima": 0.0, "glat": 0.0,
            "gfreio": 0.0, "gacel": 0.0, "alt_min": [None] * 4, "curso": [[None, None] for _ in range(4)],
            "vmax": 0.0, "marcha_vmax": 0, "giro_vmax": 0.0, "trocas": [], "giro_red": 0, "box": False}


class Dinamica:
    def __init__(self):
        self.carro = None
        self._novo_carro()
        self.limpar()

    def _novo_carro(self):
        self.raio = [deque(maxlen=60) for _ in range(4)]  # rotacao / velocidade, por roda
        self.sinal = 0            # sentido volante x giro do carro, aprendido
        self.torque = {}          # faixa de giro -> [soma, n]
        self.relacao = {}         # marcha -> amostras de giro / velocidade

    def limpar(self):
        self.t = 0.0              # relogio que so anda com o jogo rodando
        self.ant = None
        self.feitas = None
        self.volta = _nova_volta()
        self.voltas = deque(maxlen=10)
        self.conta = {"trav": [0] * 4, "pat": [0] * 4, "fora": 0, "contra": 0}
        self.ativo = {"trav": [False] * 4, "pat": [False] * 4, "contra": -9.0}
        self.fora = None
        self.totais = {"travadas": 0, "patinadas": 0, "saidas": 0, "tempo_fora": 0.0, "tempo": 0.0}
        self.toques = []
        self.col = None
        self.toque_pend = None
        self.larg = None
        self.largada = None
        self.marcha = 0
        self.giro = deque(maxlen=3)
        self.gsuave = [0.0, 0.0]
        self.avisos = {}
        self.vento = None
        self.vento_base = None
        self.vento_cand = None
        self.dir_reta = None

    def _avisar(self, tel, chave, texto, intervalo):
        if self.t - self.avisos.get(chave, -1e9) < intervalo:
            return False
        self.avisos[chave] = self.t
        tel.eventos.append(texto)
        return True

    # ------------------------------------------------------------ por tick
    def atualizar(self, tel, d, agora):
        dt = agora - self.ant if self.ant is not None else 0.0
        self.ant = agora
        if d.mGameState != 2:
            self.larg = None  # pausou no meio da largada: a medida nao vale
            return
        dt = min(max(dt, 0.0), 0.5)
        self.t += dt
        carro = shm.texto(d.mCarName)
        if carro != self.carro:
            self.carro = carro
            self._novo_carro()
        j = tel._jogador_idx(d)
        p = d.mParticipantInfo[j]
        self._largada(tel, d, p)
        self._toque(tel, d, j)
        self._vento(tel, d, dt)
        if self.feitas is None:
            self.feitas = p.mLapsCompleted
        if p.mLapsCompleted != self.feitas:
            if p.mLapsCompleted == self.feitas + 1:
                self._fim_de_volta(tel, d, p)
            self.feitas = p.mLapsCompleted
            self.volta = _nova_volta()
        if d.mPitMode != 0:
            self.volta["box"] = True
            self.fora = None
            self.marcha = 0
            return
        frac = p.mCurrentLapDistance / d.mTrackLength if d.mTrackLength > 0 else 0.0
        frac = min(max(frac, 0.0), 0.999)
        v = self.volta
        v["tempo"] += dt
        self.totais["tempo"] += dt
        self._rodas(d, frac)
        self._terreno(tel, d, frac, dt)
        self._ajudas(d, dt)
        self._motor(tel, d, dt)
        self._chassi(d, frac)

    # ------------------------------------------------------------ rodas
    def _rodas(self, d, frac):
        vel = d.mSpeed
        rps = [abs(d.mTyreRPS[r]) for r in range(4)]
        reta = abs(d.mSteering) < 0.05 and abs(d.mAngularVelocity[1]) < 0.05
        if vel > 25 and reta and d.mBrake < 0.02 and (d.mThrottle < 0.5 or vel > 50) and min(rps) > 0:
            for r in range(4):
                self.raio[r].append(rps[r] / vel)
        if len(self.raio[0]) < 20:
            return
        for r in range(4):
            razao = rps[r] / (vel * _mediana(self.raio[r])) if vel > 5 else 1.0
            no_chao = bool(d.mTyreFlags[r] & 4) or not any(d.mTyreFlags)
            trav = no_chao and vel > 10 and d.mBrake > 0.2 and razao < 0.65
            pat = no_chao and vel > 5 and d.mThrottle > 0.3 and razao > 1.25
            for chave, agora_sim in (("trav", trav), ("pat", pat)):
                # tres leituras seguidas (~0,15 s) para contar; rearma quando solta
                if not agora_sim:
                    self.conta[chave][r] = 0
                    self.ativo[chave][r] = False
                    continue
                self.conta[chave][r] += 1
                if self.conta[chave][r] == 3 and not self.ativo[chave][r]:
                    self.ativo[chave][r] = True
                    self.volta[chave].append((frac, r))
                    self.totais["travadas" if chave == "trav" else "patinadas"] += 1

    def _terreno(self, tel, d, frac, dt):
        nfora = sum(1 for r in range(4) if d.mTerrain[r] in FORA)
        nesc = sum(1 for r in range(4) if d.mTerrain[r] in ESCAPE)
        if nfora >= 3 or nfora + nesc == 4:
            self.totais["tempo_fora"] += dt
            if self.fora is None:
                self.fora = {"frac": frac, "t": 0.0, "terra": False, "dito": False}
            self.fora["t"] += dt
            self.fora["terra"] |= nfora >= 3
            if self.fora["t"] >= 0.4 and d.mSpeed > 8 and not self.fora["dito"]:
                self.fora["dito"] = True
                self.volta["fora"].append((frac, self.fora["terra"]))
                self.totais["saidas"] += 1
        elif self.fora:
            f, self.fora = self.fora, None
            # pista de terra (rallycross) fica "fora" o tempo todo: nao avisa
            normal = self.totais["tempo_fora"] < 0.15 * max(60.0, self.totais["tempo"])
            rodou = self.ant - getattr(tel.memoria, "ult_reacao", 0.0) < 10  # ja falou da rodada
            if f["dito"] and f["terra"] and normal and not rodou:
                self._avisar(tel, "fora", f"[pilotagem] Saiu da pista {_onde(f['frac'], d)} e voltou. "
                             "Pneus sujos: cuidado nas proximas curvas.", 240)

    def _ajudas(self, d, dt):
        v = self.volta
        if d.mBrake > 0.1 and d.mSpeed > 8:
            v["freando"] += dt
            v["abs"] += dt if d.mAntiLockActive else 0.0
        if d.mThrottle > 0.3 and d.mSpeed > 8:
            v["acelerando"] += dt
            v["tcs"] += dt if d.mCarFlags & CAR_TCS else 0.0

    # ------------------------------------------------------------ motor, cambio, embreagem
    def _motor(self, tel, d, dt):
        g, rpm = d.mGear, d.mRpm
        if d.mClutchOverheated:
            self._avisar(tel, "embreagem", "[carro] Embreagem superaquecida, perdendo forca. "
                         "Evite soltar devagar e nao segure o carro na embreagem.", 180)
        if g > 0 and d.mMaxRPM > 0:
            if self.marcha > 0 and g == self.marcha + 1 and self.giro and d.mThrottle > 0.5:
                self.volta["trocas"].append((self.marcha, max(self.giro)))
            if g != self.marcha:
                self.giro.clear()
                self.marcha = g
            elif d.mClutch < 0.05:
                self.giro.append(rpm)
                if d.mSpeed > 10 and not any(self.ativo["pat"]):
                    self.relacao.setdefault(g, deque(maxlen=50)).append(rpm / d.mSpeed)
                if d.mThrottle > 0.97 and d.mEngineTorque > 0 and g >= 2:
                    s = self.torque.setdefault(int(rpm // 250), [0.0, 0])
                    s[0] += d.mEngineTorque
                    s[1] += 1
                if d.mThrottle > 0.9 and rpm >= 0.99 * d.mMaxRPM:
                    self.volta["limitador"] += dt
                    if g == d.mNumGears:
                        self.volta["limitador_ultima"] += dt
                if d.mThrottle < 0.2 and rpm > 1.03 * d.mMaxRPM:
                    self.volta["giro_red"] += 1

    def _troca_ideal(self, d):
        """marcha -> giro em que a potencia na marcha seguinte passa a da atual."""
        pot = {b * 250 + 125: s / n * (b * 250 + 125) for b, (s, n) in self.torque.items() if n >= 5}
        if len(pot) < 8:
            return {}
        giros = sorted(pot)

        def potencia(r):
            perto = min(giros, key=lambda x: abs(x - r))
            return pot[perto] if abs(perto - r) <= 300 else None
        r = {}
        for g in self.relacao:
            if g + 1 not in self.relacao or len(self.relacao[g]) < 10 or len(self.relacao[g + 1]) < 10:
                continue
            queda = _mediana(self.relacao[g + 1]) / _mediana(self.relacao[g])
            if not 0.5 < queda < 0.98:
                continue
            for x in giros:
                depois = potencia(x * queda)
                if depois is not None and x > giros[len(giros) // 3] and depois >= pot[x]:
                    r[g] = x
                    break
            else:
                r[g] = giros[-1]
        return r

    # ------------------------------------------------------------ chassi
    def _chassi(self, d, frac):
        v = self.volta
        # media curta para tirar os trancos de zebra
        self.gsuave[0] += (abs(d.mLocalAcceleration[0]) / G - self.gsuave[0]) * 0.3
        self.gsuave[1] += (abs(d.mLocalAcceleration[2]) / G - self.gsuave[1]) * 0.3
        lat, lon = min(self.gsuave[0], 8.0), min(self.gsuave[1], 8.0)
        v["glat"] = max(v["glat"], lat)
        if d.mBrake > 0.3:
            v["gfreio"] = max(v["gfreio"], lon)
        elif d.mThrottle > 0.5:
            v["gacel"] = max(v["gacel"], lon)
        if d.mSpeed > v["vmax"]:
            v["vmax"] = d.mSpeed
            v["marcha_vmax"], v["giro_vmax"] = d.mGear, d.mRpm / d.mMaxRPM if d.mMaxRPM > 0 else 0.0
            if d.mSpeed > 30:
                self.dir_reta = math.atan2(d.mWorldVelocity[2], d.mWorldVelocity[0])
        for r in range(4):
            if d.mTyreFlags[r] & 4 or not any(d.mTyreFlags):
                a = d.mRideHeight[r] * 10  # cm -> mm
                v["alt_min"][r] = a if v["alt_min"][r] is None else min(v["alt_min"][r], a)
            c = d.mSuspensionTravel[r] * 1000
            m = v["curso"][r]
            m[0] = c if m[0] is None else min(m[0], c)
            m[1] = c if m[1] is None else max(m[1], c)
        # contra-esterco: volante para o lado oposto do giro, com a traseira escorregando
        yaw, vol = d.mAngularVelocity[1], d.mSteering
        if d.mSpeed < 12:
            self.conta["contra"] = 0
            return
        if abs(vol) > 0.05 and abs(yaw) > 0.1:
            self.sinal = max(-400, min(400, self.sinal + (1 if vol * yaw > 0 else -1)))
        deriva = math.degrees(math.atan2(abs(d.mLocalVelocity[0]), abs(d.mLocalVelocity[2]) + 0.1))
        if (abs(self.sinal) >= 200 and abs(yaw) > 0.25 and abs(vol) > 0.04 and deriva > 4
                and vol * yaw * self.sinal < 0):
            self.conta["contra"] += 1
            if self.conta["contra"] == 4 and self.t - self.ativo["contra"] > 1.5:
                self.ativo["contra"] = self.t
                v["contra"].append((frac, 0))
        else:
            self.conta["contra"] = 0

    # ------------------------------------------------------------ toques
    def _toque(self, tel, d, j):
        col = (d.mLastOpponentCollisionIndex, round(d.mLastOpponentCollisionMagnitude, 3))
        if self.col is None:
            self.col = col
        elif col != self.col:
            self.col = col
            i, forca = col
            if 0 <= i < min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX) and i != j and forca > 0:
                eu, ele = d.mParticipantInfo[j].mWorldPosition, d.mParticipantInfo[i].mWorldPosition
                dist = math.hypot(eu[0] - ele[0], eu[2] - ele[2])
                nome = shm.texto(d.mParticipantInfo[i].mName) if dist < 25 else None
                volta = d.mParticipantInfo[j].mLapsCompleted + 1
                print(f"[dados] toque indice {i} ({nome}) forca {forca} distancia {dist:.0f} m")
                ult = self.toques[-1] if self.toques else None
                if ult and ult["com"] == (nome or "outro carro") and self.t - ult["t"] < 3:
                    ult["forca"] = max(ult["forca"], forca)  # raspando: e o mesmo toque
                    ult["t"] = self.t
                    if self.toque_pend:
                        self.toque_pend["t"] = self.t   # so diz se deu dano quando o contato acabar
                else:
                    self.toques.append({"com": nome or "outro carro", "forca": forca, "volta": volta, "t": self.t})
                    if self.toque_pend is None:
                        self.toque_pend = {"t": self.t, "k": len(self.toques) - 1, "dano": self._dano(d)}
        tp = self.toque_pend
        if tp and self.t - tp["t"] >= 3:  # espera para saber se deu dano
            self.toque_pend = None
            novo = self._dano(d) - tp["dano"]
            tq = self.toques[tp["k"]]
            tq["dano_pct"] = round(max(0.0, novo) * 100)
            # com dano, quem avisa e o [dano] da saude.py, que ja diz com quem foi
            if novo < 0.05 and _na_corrida(d) and tq["com"] != "outro carro":
                n = sum(1 for x in self.toques if x["com"] == tq["com"])
                extra = f" Ja e o {n}o toque com ele." if n > 1 else ""
                self._avisar(tel, "toque", f"[toque] Toque com {tq['com']}, sem dano no carro.{extra}", 60)

    @staticmethod
    def _dano(d):
        return max(d.mAeroDamage, d.mEngineDamage, *(d.mSuspensionDamage[r] for r in range(4)))

    def ultimo_toque(self):
        """Com quem foi a batida dos ultimos 4 s (usado no aviso de dano)."""
        if self.toques and self.t - self.toques[-1]["t"] < 4:
            return self.toques[-1]["com"]
        return None

    # ------------------------------------------------------------ largada
    def _largada(self, tel, d, p):
        if d.mSessionState != CORRIDA:
            return
        if d.mRaceState == NAO_LARGOU:
            if d.mSpeed < 1:
                self.larg = {"pos": p.mRacePosition, "t0": None, "mov": None, "cem": None, "pat": 0.0,
                             "controle": False}
            elif self.larg and d.mSpeed > 5:
                self.larg = None  # largada lancada
            return
        lg = self.larg
        if not lg or d.mRaceState != CORRENDO:
            return
        if lg["t0"] is None:
            lg["t0"] = lg["ult"] = self.t
        t = self.t - lg["t0"]
        if lg["mov"] is None and d.mSpeed > 0.7:
            lg["mov"] = t
        if lg["cem"] is None and d.mSpeed >= 27.78:
            lg["cem"] = t
        if any(self.ativo["pat"]) and t < 8:
            lg["pat"] += self.t - lg["ult"]
        lg["ult"] = self.t
        lg["controle"] |= d.mLaunchStage > 0
        if t < 20:
            return
        self.larg = None
        if lg["mov"] is None:
            return
        r = {"reacao_s": round(lg["mov"], 2), "largou_em": lg["pos"], "posicao_apos_20s": p.mRacePosition,
             "patinou_s": round(lg["pat"], 1) if len(self.raio[0]) >= 20 else None}  # None: rodas ainda nao medidas
        if lg["cem"]:
            r["zero_a_100_s"] = round(lg["cem"] - lg["mov"], 1)
        if lg["controle"]:
            r["controle_de_largada"] = True
        self.largada = r
        ganho = lg["pos"] - p.mRacePosition
        txt = (f"ganhou {ganho}" if ganho > 0 else f"perdeu {-ganho}") + " posicoes" if ganho else "manteve a posicao"
        cem = f", 0 a 100 em {r['zero_a_100_s']} s" if lg["cem"] else ""
        pat = f", patinou {r['patinou_s']} s" if (r["patinou_s"] or 0) >= 0.5 else ""
        tel.eventos.append(f"[largada] Largada: reacao {r['reacao_s']} s{cem}{pat}, {txt} (P{p.mRacePosition}).")

    # ------------------------------------------------------------ vento
    def _vento(self, tel, d, dt):
        # vetor do vento com media de ~20 s; so avisa mudanca que dura 60 s
        x, y = d.mWindSpeed * d.mWindDirectionX, d.mWindSpeed * d.mWindDirectionY
        if self.vento is None:
            self.vento = [x, y]
            return
        a = min(1.0, dt / 20.0)
        self.vento[0] += (x - self.vento[0]) * a
        self.vento[1] += (y - self.vento[1]) * a
        if self.vento_base is None:
            if self.t > 60:
                self.vento_base = list(self.vento)
            return
        f0, f1 = math.hypot(*self.vento_base), math.hypot(*self.vento)
        giro = 0.0
        if f0 > 1 and f1 > 1:
            giro = abs(math.degrees(math.atan2(self.vento[1], self.vento[0])
                                    - math.atan2(self.vento_base[1], self.vento_base[0])))
            giro = min(giro, 360 - giro)
        forca_mudou = abs(f1 - f0) >= max(3.0, 0.4 * f0)
        virou = giro >= 50 and max(f0, f1) >= 3
        if not (forca_mudou or virou):
            self.vento_cand = None
            return
        if self.vento_cand is None:
            self.vento_cand = self.t
        elif self.t - self.vento_cand >= 60:
            self.vento_cand = None
            self.vento_base = list(self.vento)
            if not _na_corrida(d) or d.mPitMode != 0:
                return
            partes = []
            if forca_mudou:
                partes.append("ficou mais forte" if f1 > f0 else "enfraqueceu")
            if virou:
                partes.append("mudou de direcao")
            self._avisar(tel, "vento", f"[vento] O vento {' e '.join(partes)}. "
                         "Confira o ponto de freada na proxima volta.", 600)

    def clima(self, d):
        r = {"ar_c": round(d.mAmbientTemperature), "pista_c": temp_pista(d),
             "chuva_0_a_1": round(d.mRainDensity, 2), "vento_velocidade": round(d.mWindSpeed, 1)}
        if self.dir_reta is not None and d.mWindSpeed > 1:
            ang = math.degrees(math.atan2(d.mWindDirectionY, d.mWindDirectionX) - self.dir_reta) % 180
            ang = min(ang, 180 - ang)
            r["vento_na_reta_principal"] = ("alinhado com a reta" if ang < 30 else
                                            "atravessado" if ang > 60 else "na diagonal")
        v = [x["vmax"] * 3.6 for x in self.voltas if not x["box"]]
        if len(v) >= 2:
            r["velocidade_final_ultimas_voltas_kmh"] = [round(x) for x in v[-5:]]
        r["obs"] = ("O jogo nao diz se o vento e contra ou a favor. Se a velocidade final caiu entre as voltas, "
                    "sem trafego, e sinal de vento contra na reta.")
        return r

    # ------------------------------------------------------------ fim de volta
    def _fim_de_volta(self, tel, d, p):
        v = self.volta
        v["n"] = p.mLapsCompleted
        self.voltas.append(v)
        if v["box"] or not _na_corrida(d):
            return
        # roda travando sempre no mesmo lugar (3 vezes em 3 voltas, mesmo eixo)
        lugar = self._repetido("trav")
        if lugar and self._volta_livre("trav", 6):
            eixo = "dianteira" if lugar[1] == 0 else "traseira"
            dica = ("alivie a pressao no fim da freada ou jogue o freio um pouco para tras" if lugar[1] == 0
                    else "jogue o freio um pouco para a frente")
            tel.eventos.append(f"[pilotagem] Roda {eixo} travando sempre {_onde(lugar[0], d)} "
                               f"({lugar[2]} vezes em 3 voltas): {dica}.")
            return
        lugar = self._repetido("pat")
        if lugar and self._volta_livre("pat", 6):
            tel.eventos.append(f"[pilotagem] Patinando sempre {_onde(lugar[0], d)} ({lugar[2]} vezes em 3 voltas): "
                               "acelere mais progressivo na saida.")
            return
        if v["limitador"] >= 1.5 and self._volta_livre("limitador", 8):
            if v["limitador_ultima"] > v["limitador"] / 2:
                dica = "a ultima marcha esta curta para essa pista: alongue o cambio no acerto ou aproveite o vacuo"
            else:
                dica = "troque de marcha um pouco antes"
            tel.eventos.append(f"[cambio] Bateu no limitador por {v['limitador']:.1f} s nessa volta: {dica}.")

    def _volta_livre(self, chave, voltas):
        n = self.voltas[-1]["n"]
        if n - self.avisos.get(("volta", chave), -99) < voltas:
            return False
        self.avisos[("volta", chave)] = n
        return True

    def _repetido(self, chave):
        """(fracao, eixo, vezes) do lugar onde mais se repetiu nas ultimas 3 voltas, com pelo menos 3."""
        grupos = {}
        for v in list(self.voltas)[-3:]:
            vistos = set()
            for frac, r in v[chave]:
                k = (round(frac * N_TRECHOS) % N_TRECHOS, r // 2)
                if k not in vistos:  # as duas rodas do eixo no mesmo lugar contam uma vez
                    vistos.add(k)
                    grupos.setdefault(k, []).append(frac)
        if not grupos:
            return None
        k = max(grupos, key=lambda x: len(grupos[x]))
        return (_mediana(grupos[k]), k[1], len(grupos[k])) if len(grupos[k]) >= 3 else None

    # ------------------------------------------------------------ consultas
    def ajustes(self, d):
        """Ajustes atuais que o jogo informa (vai no estado_do_carro e no acerto)."""
        r = {}
        for nome, x in (("abs", d.mAntiLockSetting), ("controle_de_tracao", d.mTractionControlSetting)):
            r[nome] = "nao informado (o carro pode nao ter)" if x < 0 else x
        if any(abs(w) > 1e-6 for w in d.mWings):
            r["asa_dianteira_0_a_1"], r["asa_traseira_0_a_1"] = round(d.mWings[0], 2), round(d.mWings[1], 2)
        if d.mBrakeBias > 0:
            r["freio_na_frente_pct"] = round(d.mBrakeBias * 100, 1)
        if d.mClutchTemp > 200:
            r["embreagem_c"] = round(d.mClutchTemp - 273.15)
            r["embreagem_desgaste_pct"] = round(d.mClutchWear * 100, 1)
        return r

    def _limpas(self, k=3):
        return [v for v in self.voltas if not v["box"]][-k:]

    def para_acerto(self, d):
        """Dados medidos nas ultimas voltas que sustentam uma mudanca de acerto."""
        voltas = self._limpas()
        r = {"ajustes_atuais": self.ajustes(d)}
        if not voltas:
            return r
        n = len(voltas)
        frente = sum(1 for v in voltas for _, x in v["trav"] if x < 2)
        tras = sum(1 for v in voltas for _, x in v["trav"] if x >= 2)
        r["por_volta"] = {"travadas_dianteiras": round(frente / n, 1), "travadas_traseiras": round(tras / n, 1),
                          "patinadas": round(sum(len(v["pat"]) for v in voltas) / n, 1),
                          "correcoes_de_traseira": round(sum(len(v["contra"]) for v in voltas) / n, 1)}
        u = voltas[-1]
        r["forca_g_maxima"] = {"curva": round(u["glat"], 1), "freada": round(u["gfreio"], 1),
                               "aceleracao": round(u["gacel"], 1)}
        r["velocidade_final_kmh"] = round(u["vmax"] * 3.6)
        obs = []
        if u["marcha_vmax"] and d.mNumGears > 0:
            topo = u["marcha_vmax"] >= d.mNumGears
            r["no_ponto_mais_rapido"] = {"marcha": u["marcha_vmax"], "de": d.mNumGears,
                                         "giro_pct_do_limite": round(u["giro_vmax"] * 100)}
            if not topo:
                obs.append("nem usou a ultima marcha na volta: cambio longo demais, encurte a marcha final")
            elif u["giro_vmax"] < .93:
                obs.append("na ultima marcha o giro ficou longe do limite: cambio longo, encurte a marcha final")
        if all(x is not None for x in u["alt_min"]) and any(abs(x) > 1e-3 for x in u["alt_min"]):
            r["altura_minima_mm"] = {RODAS[i]: round(x) for i, x in enumerate(u["alt_min"])}
            if min(u["alt_min"]) < 3:
                obs.append("o carro esta raspando no chao: suba a altura ou endureca as molas")
        if all(m[0] is not None and m[1] - m[0] > 1 for m in u["curso"]):
            r["curso_de_suspensao_usado_mm"] = {RODAS[i]: round(m[1] - m[0]) for i, m in enumerate(u["curso"])}
        if frente / n >= 3:
            obs.append("trava muito a frente: menos pressao de freio ou freio mais para tras")
        if tras / n >= 2:
            obs.append("trava a traseira: freio mais para a frente")
        ac, fr = sum(v["acelerando"] for v in voltas), sum(v["freando"] for v in voltas)
        tcs = sum(v["tcs"] for v in voltas) / ac if ac else 0
        ab = sum(v["abs"] for v in voltas) / fr if fr else 0
        if 0 < ab < 0.95:
            r["abs_atuando_pct_das_freadas"] = round(ab * 100)
        if 0 < tcs < 0.95:  # sempre ligado = so diz que existe, nao que esta atuando
            r["tracao_atuando_pct_das_aceleracoes"] = round(tcs * 100)
            if tcs > 0.35 and d.mTractionControlSetting > 0:
                obs.append("o controle de tracao corta muito: teste um nivel a menos ou acelere mais progressivo")
        if sum(len(v["pat"]) for v in voltas) / n >= 4 and d.mTractionControlSetting >= 0:
            obs.append("patina bastante: teste um nivel a mais de controle de tracao")
        if sum(v["limitador_ultima"] for v in voltas) / n >= 1.5:
            obs.append("bate no limitador na ultima marcha: cambio mais longo ou mais asa")
        if obs:
            r["o_que_os_dados_apontam"] = obs
        return r

    def consulta(self, d):
        """Ferramenta pilotagem."""
        voltas = self._limpas()
        r = {}
        if voltas:
            r["voltas_analisadas"] = len(voltas)
            for chave, nome in (("trav", "rodas_travando"), ("pat", "patinadas"), ("contra", "correcoes_de_traseira"),
                                ("fora", "saidas_de_pista")):
                itens = [(f, x) for v in voltas for f, x in v[chave]]
                info = {"total": len(itens)}
                if itens:
                    grupos = {}
                    for f, x in itens:
                        grupos.setdefault(round(f * N_TRECHOS), []).append((f, x))
                    top = sorted(grupos.values(), key=len, reverse=True)[:3]
                    info["onde"] = [f"{_onde(_mediana([f for f, _ in g]), d)}: {len(g)}x"
                                    + (f" ({', '.join(sorted({RODAS[x] for _, x in g}))})" if chave in ("trav", "pat") else "")
                                    for g in top]
                r[nome] = info
            if len(self.raio[0]) < 20:
                r["obs"] = "Ainda aprendendo o tamanho das rodas; travadas e patinadas podem faltar."
            ideal = self._troca_ideal(d)
            trocas = {}
            for v in voltas:
                for g, rpm in v["trocas"]:
                    trocas.setdefault(g, []).append(rpm)
            if trocas:
                r["cambio"] = {"trocas": [
                    {"marcha": f"{g} para {g + 1}", "voce_troca_a_rpm": round(sum(x) / len(x), -1),
                     **({"ideal_rpm": ideal[g]} if g in ideal else {})} for g, x in sorted(trocas.items())],
                    "limitador_s_por_volta": round(sum(v["limitador"] for v in voltas) / len(voltas), 1)}
                if any(v["giro_red"] for v in voltas):
                    r["cambio"]["obs"] = "giro passou do limite em reducoes: reduza um pouco mais tarde"
        if self.largada:
            r["largada"] = self.largada
        if self.toques:
            r["toques"] = [{k: x[k] for k in ("com", "volta", "dano_pct") if k in x} for x in self.toques[-8:]]
        if d.mClutchTemp > 200:
            r["embreagem"] = {"temperatura_c": round(d.mClutchTemp - 273.15), "superaquecida": bool(d.mClutchOverheated),
                              "desgaste_pct": round(d.mClutchWear * 100, 1)}
        return r or {"erro": "Preciso de uma volta completa para analisar a pilotagem."}

    def para_relatorio(self):
        return {"toques": len(self.toques), "saidas_de_pista": self.totais["saidas"],
                "travadas": self.totais["travadas"], "largada": self.largada}


def temp_pista(d):
    """O jogo as vezes manda 0 na pista (visto com chuva): nesse caso nao ha medida."""
    t = d.mTrackTemperature
    return round(t) if abs(t) > 0.01 else "o jogo nao informou"


def _onde(frac, d):
    return f"aos {frac * d.mTrackLength / 1000:.1f} km ({frac * 100:.0f}% da volta)".replace(".", ",", 1)
