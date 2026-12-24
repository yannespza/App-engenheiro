"""Memoria do piloto por pista e carro, briefing antes da largada e reacoes do radio (v0.13).

- memoria.json (em %APPDATA%/AMS2 Engenheiro): por "pista|carro" guarda recorde, consumo medio,
  voltas, voltas invalidadas, rodadas e resultados de corrida.
- Briefing: na grelha de largada, junta corrida, clima, combustivel, posicao de largada, rivais e a
  memoria dessa pista; manda um aviso para o engenheiro falar o briefing.
- Reacoes: rodada, batida forte e fim de corrida viram avisos para o radio reagir com personalidade.

Roda dentro do lock da Telemetria.
"""
import json
import threading
import time

import ams2_shm as shm
import dinamica

TREINO, QUALI, CORRIDA = 1, 3, 5
NAO_LARGOU, CORRENDO, TERMINOU = 1, 2, 3


def _fmt(seg):
    if not seg or seg <= 0:
        return None
    m, s = divmod(seg, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


class Memoria:
    def __init__(self, arquivo=None):
        self.arquivo = arquivo
        self.dados = {}
        self._gravar_lock = threading.Lock()
        if arquivo and arquivo.exists():
            try:
                self.dados = json.loads(arquivo.read_text(encoding="utf-8"))
            except Exception:
                self.dados = {}
        self.limpar()

    def limpar(self):
        self.chave = None
        self.feitas = None
        self.fuel_inicio = None
        self.briefing_feito = False
        self.fim_feito = False
        self.vel_ant = None
        self.ult_reacao = 0.0
        self.recorde_inicio = None
        self.recorde_avisado = False

    def _salvar(self):
        if not self.arquivo:
            return
        dados = json.dumps(self.dados, ensure_ascii=False, indent=1)
        def gravar():
            with self._gravar_lock:
                try:
                    self.arquivo.write_text(dados, encoding="utf-8")
                except Exception as e:
                    print("memoria:", e)
        threading.Thread(target=gravar, daemon=True).start()

    def _reg(self):
        return self.dados.setdefault(self.chave, {
            "pista": self.chave.split("|")[0], "carro": self.chave.split("|")[1],
            "recorde_s": None, "recorde_data": None, "consumo_medio_l": None, "voltas": 0,
            "voltas_invalidas": 0, "rodadas": 0, "corridas": []})

    # ------------------------------------------------------------ por tick
    def atualizar(self, tel, d, agora):
        if d.mGameState != 2:
            return
        pista = shm.texto(d.mTrackLocation)
        variante = shm.texto(d.mTrackVariation)
        carro = shm.texto(d.mCarName)
        if not pista or not carro:
            return
        chave = f"{pista} {variante}".strip() + "|" + carro
        if chave != self.chave:
            self.chave = chave
            self.recorde_inicio = self._reg().get("recorde_s")
        j = tel._jogador_idx(d)
        p = d.mParticipantInfo[j]
        if self.feitas is None:
            self.feitas = p.mLapsCompleted
            self.fuel_inicio = d.mFuelLevel * d.mFuelCapacity
        if p.mLapsCompleted != self.feitas:
            if p.mLapsCompleted == self.feitas + 1:
                self._fim_de_volta(tel, d)
            self.feitas = p.mLapsCompleted
            self.fuel_inicio = d.mFuelLevel * d.mFuelCapacity
        self._briefing(tel, d)
        self._reacoes(tel, d, agora)
        self._fim_de_corrida(tel, d, p)

    def _fim_de_volta(self, tel, d):
        r = self._reg()
        r["voltas"] += 1
        if d.mLapInvalidated:
            r["voltas_invalidas"] += 1
        t = d.mLastLapTime
        if t > 0 and not d.mLapInvalidated and d.mPitMode == 0:
            if r["recorde_s"] is None or t < r["recorde_s"]:
                r["recorde_s"], r["recorde_data"] = round(t, 3), time.strftime("%Y-%m-%d")
                antigo = self.recorde_inicio
                if antigo and t < antigo and not self.recorde_avisado:
                    self.recorde_avisado = True  # avisa uma vez por sessao; o resto so grava
                    tel.eventos.append(f"[memoria] Recorde pessoal neste carro e pista: {_fmt(t)}, "
                                       f"{antigo - t:.3f} s melhor que o antigo ({_fmt(antigo)}).")
        fuel = d.mFuelLevel * d.mFuelCapacity
        if self.fuel_inicio is not None and d.mPitMode == 0:
            g = self.fuel_inicio - fuel
            if 0 < g < d.mFuelCapacity * 0.5:
                c = r["consumo_medio_l"]
                r["consumo_medio_l"] = round(g if c is None else c * 0.8 + g * 0.2, 3)
        self._salvar()

    # ------------------------------------------------------------ briefing
    def _briefing(self, tel, d):
        if self.briefing_feito or d.mSessionState != CORRIDA or d.mRaceState != NAO_LARGOU:
            return
        if d.mSpeed > 1:
            return
        self.briefing_feito = True
        tel.eventos.append("[briefing] O piloto esta no grid. Chame a ferramenta briefing e faca o briefing da largada "
                           "em no maximo tres frases: corrida e combustivel, clima, e quem vigiar.")

    def briefing(self, tel, d):
        j = tel._jogador_idx(d)
        p = d.mParticipantInfo[j]
        carros = tel._carros(d)
        r = {
            "pista": shm.texto(d.mTrackLocation), "carro": shm.texto(d.mCarName),
            "largada_posicao": p.mRacePosition, "carros": len(carros),
            "voltas": d.mLapsInEvent or None,
            "clima": {"chuva": round(d.mRainDensity, 2), "ar_c": round(d.mAmbientTemperature),
                      "pista_c": dinamica.temp_pista(d)},
            "combustivel_litros": round(d.mFuelLevel * d.mFuelCapacity, 1),
        }
        reg = self.dados.get(self.chave) if self.chave else None
        if reg:
            r["memoria"] = self._resumo(reg)
            c = reg.get("consumo_medio_l")
            voltas = d.mLapsInEvent
            if c and voltas:
                precisa = c * (voltas + 0.5)
                r["combustivel_precisa_l"] = round(precisa, 1)
                r["da_sem_parar"] = precisa <= d.mFuelCapacity
                r["sobra_ou_falta_l"] = round(r["combustivel_litros"] - precisa, 1)
        # rivais: quem larga logo a frente e atras, e os mais rapidos pela melhor volta da sessao anterior
        perto = [c for c in carros if not c["e_voce"] and abs(c["posicao"] - p.mRacePosition) <= 1]
        r["larga_perto"] = [f"P{c['posicao']} {c['piloto']}" for c in sorted(perto, key=lambda c: c["posicao"])]
        rapidos = sorted((c for c in carros if not c["e_voce"] and d.mFastestLapTimes[c["idx"]] > 0),
                         key=lambda c: d.mFastestLapTimes[c["idx"]])[:3]
        if rapidos:
            r["mais_rapidos"] = [f"{c['piloto']} ({_fmt(d.mFastestLapTimes[c['idx']])})" for c in rapidos]
        r["obs"] = "Fale curto: voltas e se o combustivel da, clima, e um ou dois nomes para vigiar."
        return r

    # ------------------------------------------------------------ reacoes
    def _reacoes(self, tel, d, agora):
        v = d.mSpeed
        ant = self.vel_ant
        if ant is None or agora - ant[1] >= 0.095:  # compara com ~0,1 s atras, seja qual for o ritmo de leitura
            self.vel_ant = (v, agora)
        if d.mPitMode != 0 or d.mRaceState != CORRENDO or agora - self.ult_reacao < 20:
            return
        yaw = abs(d.mAngularVelocity[1])
        if v > 8 and yaw > 2.2:
            self.ult_reacao = agora
            if self.chave:
                self._reg()["rodadas"] += 1
            tel.eventos.append("[reacao] O piloto rodou. Reaja curto, no seu estilo, e diga para voltar com cuidado.")
            return
        if ant and 0 < agora - ant[1] <= 0.3 and ant[0] - v > 12 and ant[0] > 20:
            self.ult_reacao = agora
            tel.eventos.append(f"[reacao] Batida forte (perdeu {(ant[0] - v) * 3.6:.0f} km/h de uma vez). "
                               "Reaja no seu estilo e pergunte se o carro esta bem; olhe estado_do_carro se ele pedir.")

    def _fim_de_corrida(self, tel, d, p):
        if self.fim_feito or d.mSessionState != CORRIDA or d.mRaceState != TERMINOU:
            return
        self.fim_feito = True
        pos = p.mRacePosition
        n = len([1 for i in range(max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX)))
                 if d.mParticipantInfo[i].mIsActive])
        if self.chave:
            self._reg()["corridas"].append({"data": time.strftime("%Y-%m-%d"), "posicao": pos, "carros": n})
            self._reg()["corridas"] = self._reg()["corridas"][-20:]
            self._salvar()
        if pos == 1:
            tel.eventos.append("[reacao] VITORIA! O piloto venceu a corrida. Comemore no seu estilo, curto e empolgado.")
        elif pos <= 3:
            tel.eventos.append(f"[reacao] Terminou em P{pos}, no podio. Comemore no seu estilo.")
        else:
            tel.eventos.append(f"[reacao] Corrida terminada em P{pos} de {n}. Reaja no seu estilo, uma frase.")

    # ------------------------------------------------------------ consulta
    def _resumo(self, reg):
        corridas = reg.get("corridas", [])
        return {
            "recorde": _fmt(reg.get("recorde_s")), "recorde_data": reg.get("recorde_data"),
            "consumo_medio_l": reg.get("consumo_medio_l"), "voltas_dadas": reg.get("voltas", 0),
            "voltas_invalidadas": reg.get("voltas_invalidas", 0), "rodadas": reg.get("rodadas", 0),
            "corridas": len(corridas),
            "melhor_resultado": f"P{min(c['posicao'] for c in corridas)}" if corridas else None,
            "ultimos_resultados": [f"P{c['posicao']}" for c in corridas[-5:]],
        }

    def consulta(self, tel, d):
        if not self.chave:
            return {"erro": "Ainda nao sei a pista e o carro."}
        reg = self.dados.get(self.chave)
        r = {"pista_e_carro": self.chave.replace("|", " / ")}
        r.update(self._resumo(reg) if reg else {"obs": "Primeira vez com esse carro nessa pista."})
        if self.recorde_inicio and d.mFastestLapTimes[tel._jogador_idx(d)] > 0:
            hoje = d.mFastestLapTimes[tel._jogador_idx(d)]
            r["hoje_vs_recorde_s"] = round(hoje - self.recorde_inicio, 3)
        pista = self.chave.split("|")[0]
        outros = [(k.split("|")[1], v.get("recorde_s")) for k, v in self.dados.items()
                  if k.startswith(pista + "|") and k != self.chave and v.get("recorde_s")]
        if outros:
            r["outros_carros_nessa_pista"] = [f"{c}: {_fmt(t)}" for c, t in sorted(outros, key=lambda x: x[1])[:5]]
        return r
