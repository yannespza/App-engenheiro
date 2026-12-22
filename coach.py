"""Coach de pilotagem, modo quali e treino guiado.

- Grava cada volta do jogador em pontos por distancia (tempo, velocidade, freio, acelerador).
- Compara com a sua melhor volta valida em 24 mini-setores e diz onde perdeu mais tempo e por que
  (freou antes, passou mais lento no apice, acelerou mais tarde).
- Classificacao: temperatura de pneu na volta de saida, trafego na frente ao abrir a volta e
  diferenca para a pole depois de cada volta.
- Treino livre: plano guiado (voltas de referencia, teste de consumo, simulacao de corrida).

Roda dentro do lock da Telemetria (chamado de _atualizar e das consultas).
"""
import statistics

import ams2_shm as shm

N_MINI = 24
TREINO, QUALI, CORRIDA = 1, 3, 5


def _fmt(seg):
    m, s = divmod(seg, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


class Volta:
    def __init__(self, numero):
        self.numero = numero
        self.pontos = []  # (dist, tempo, vel, freio, acel)
        self.valida = True
        self.teve_box = False

    def add(self, dist, tempo, vel, freio, acel):
        if self.pontos and dist <= self.pontos[-1][0]:
            return
        self.pontos.append((dist, tempo, vel, freio, acel))

    def tempo_em(self, dist):
        """Tempo de volta interpolado numa distancia."""
        p = self.pontos
        if not p or dist < p[0][0] or dist > p[-1][0]:
            return None
        lo, hi = 0, len(p) - 1
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if p[mid][0] <= dist:
                lo = mid
            else:
                hi = mid
        (d0, t0, *_), (d1, t1, *_) = p[lo], p[hi]
        if d1 == d0:
            return t0
        return t0 + (t1 - t0) * (dist - d0) / (d1 - d0)

    def trecho(self, a, b):
        return [x for x in self.pontos if a <= x[0] <= b]


def _analise_trecho(minha, ref):
    """Por que perdeu tempo nesse trecho: ponto de freada, velocidade minima, retomada."""
    if len(minha) < 3 or len(ref) < 3:
        return []
    motivos = []
    f_m = next((x[0] for x in minha if x[3] > 0.25), None)
    f_r = next((x[0] for x in ref if x[3] > 0.25), None)
    if f_m is not None and f_r is not None and f_r - f_m > 8:
        motivos.append(f"freou uns {f_r - f_m:.0f} m antes")
    vmin_m = min(x[2] for x in minha)
    vmin_r = min(x[2] for x in ref)
    if vmin_r - vmin_m > 1.5:
        motivos.append(f"passou {(vmin_r - vmin_m) * 3.6:.0f} km/h mais lento no ponto mais lento")
    i_m = min(range(len(minha)), key=lambda k: minha[k][2])
    i_r = min(range(len(ref)), key=lambda k: ref[k][2])
    a_m = next((x[0] for x in minha[i_m:] if x[4] > 0.9), None)
    a_r = next((x[0] for x in ref[i_r:] if x[4] > 0.9), None)
    if a_m is not None and a_r is not None and a_m - a_r > 10:
        motivos.append(f"acelerou tudo uns {a_m - a_r:.0f} m mais tarde")
    if not motivos and vmin_m - vmin_r > 1.5:
        motivos.append("entrou rapido demais e perdeu na saida")
    return motivos


class Coach:
    def __init__(self):
        self.limpar()

    def limpar(self):
        self.atual = None
        self.voltas = []         # voltas completas (Volta)
        self.melhor = None       # melhor volta valida
        self.ultima_analise = None
        self.feitas = None
        self.sessao = None
        self.quali_avisos = set()
        self.treino = None       # estado do treino guiado
        self.treino_oferecido = False

    # ------------------------------------------------------------ gravacao
    def atualizar(self, tel, d):
        j = tel._jogador_idx(d)
        p = d.mParticipantInfo[j]
        pista = d.mTrackLength or 0
        if pista <= 0 or d.mGameState != 2:
            return
        if self.sessao != d.mSessionState:
            self.sessao = d.mSessionState
            self._ao_mudar_sessao(tel, d)
        if self.feitas is None:
            self.feitas = p.mLapsCompleted
        if p.mLapsCompleted != self.feitas:
            if self.atual and p.mLapsCompleted == self.feitas + 1:
                self._fechar_volta(tel, d)
            self.feitas = p.mLapsCompleted
            self.atual = Volta(p.mLapsCompleted + 1)
        if self.atual is None:
            self.atual = Volta(p.mLapsCompleted + 1)
        dist = p.mCurrentLapDistance
        if not self.atual.pontos and dist > pista * 0.5:
            dist = -1  # ainda e a distancia da volta anterior
        if 0 <= dist <= pista * 1.02 and d.mCurrentTime > 0:
            self.atual.add(dist, d.mCurrentTime, d.mSpeed, d.mBrake, d.mThrottle)
        if d.mLapInvalidated:
            self.atual.valida = False
        if d.mPitMode != 0:
            self.atual.teve_box = True
        if d.mSessionState == QUALI:
            self._quali_ao_vivo(tel, d, p)

    def _fechar_volta(self, tel, d):
        v = self.atual
        t = d.mLastLapTime
        pista = d.mTrackLength
        completa = len(v.pontos) > 50 and v.pontos[0][0] < pista * 0.05 and v.pontos[-1][0] > pista * 0.95
        if not completa or t <= 0:
            return
        v.tempo = t
        self.voltas.append(v)
        self.voltas = self.voltas[-40:]
        boa = v.valida and not v.teve_box
        if boa and self.melhor is not None:
            self.ultima_analise = self.comparar(v, self.melhor, pista)
            if self.ultima_analise and self.ultima_analise.get("perdeu_s", 0) > 0.25:
                pior = self.ultima_analise["onde"][0]
                if pior["perdeu_s"] >= 0.12 and d.mSessionState in (TREINO, QUALI):
                    tel.eventos.append(
                        f"[coach] Volta {_fmt(t)}, {self.ultima_analise['perdeu_s']:.2f} s da sua melhor. "
                        f"Maior perda: {pior['onde']} ({pior['perdeu_s']:.2f} s), {', '.join(pior['por_que']) or 'trecho todo mais lento'}.")
        if boa and (self.melhor is None or t < self.melhor.tempo):
            self.melhor = v
        if d.mSessionState == QUALI and boa:
            self._quali_fim_volta(tel, d, v)
        if self.treino:
            self._treino_volta(tel, d, v, boa)

    # ------------------------------------------------------------ comparacao
    def comparar(self, v, ref, pista):
        tam = pista / N_MINI
        trechos = []
        for k in range(N_MINI):
            a, b = k * tam, (k + 1) * tam
            ta0, ta1 = v.tempo_em(a if k else v.pontos[0][0]), v.tempo_em(min(b, v.pontos[-1][0]))
            tr0, tr1 = ref.tempo_em(a if k else ref.pontos[0][0]), ref.tempo_em(min(b, ref.pontos[-1][0]))
            if None in (ta0, ta1, tr0, tr1):
                continue
            perdeu = (ta1 - ta0) - (tr1 - tr0)
            trechos.append((perdeu, a, b))
        if not trechos:
            return None
        trechos.sort(reverse=True)
        onde = []
        for perdeu, a, b in trechos[:3]:
            if perdeu <= 0.03:
                break
            onde.append({
                "onde": f"trecho de {a / 1000:.1f} a {b / 1000:.1f} km ({100 * a / pista:.0f}% da volta)",
                "perdeu_s": round(perdeu, 2),
                "por_que": _analise_trecho(v.trecho(a - tam * 2, b), ref.trecho(a - tam * 2, b)),
            })
        ganhou = [t for t in trechos if t[0] < -0.03]
        return {
            "volta": _fmt(v.tempo), "melhor": _fmt(ref.tempo),
            "perdeu_s": round(v.tempo - ref.tempo, 3),
            "onde": onde,
            "onde_ganhou": [f"{a / 1000:.1f}-{b / 1000:.1f} km ({-p:.2f} s)" for p, a, b in sorted(ganhou)[:2]],
        }

    def consulta(self, tel, d):
        """Ferramenta coach: onde voce perde tempo."""
        if not self.melhor:
            return {"erro": "Preciso de pelo menos uma volta limpa (valida e sem box) para comparar."}
        ult = next((v for v in reversed(self.voltas) if v is not self.melhor and v.valida and not v.teve_box), None)
        if not ult:
            return {"melhor_volta": _fmt(self.melhor.tempo),
                    "obs": "So tenho a melhor volta; preciso de mais uma volta limpa para comparar."}
        r = self.comparar(ult, self.melhor, d.mTrackLength)
        # consistencia
        limpas = [v.tempo for v in self.voltas[-10:] if v.valida and not v.teve_box]
        if len(limpas) >= 3:
            r["consistencia_desvio_s"] = round(statistics.pstdev(limpas), 2)
        r["obs"] = "trechos medidos pela distancia na volta; 'por_que' compara com a sua melhor volta"
        return r

    # ------------------------------------------------------------ classificacao
    def _quali_ao_vivo(self, tel, d, p):
        pista = d.mTrackLength
        frac = p.mCurrentLapDistance / pista if pista else 0
        volta = p.mCurrentLap
        # saida do box: temperatura dos pneus na metade da volta de saida
        if self.atual and self.atual.teve_box and 0.45 < frac < 0.55 and ("temp", volta) not in self.quali_avisos:
            self.quali_avisos.add(("temp", volta))
            temps = [(d.mTyreTreadTemp[t] - 273.15) if d.mTyreTreadTemp[t] > 100 else d.mTyreTemp[t] for t in range(4)]
            media = sum(temps) / 4
            estado = "frios, aquece mais" if media < 70 else ("no ponto" if media < 105 else "quentes")
            tel.eventos.append(f"[quali] Pneus a {media:.0f} graus, {estado}.")
        # perto do fim da volta de saida: trafego na frente
        if self.atual and self.atual.teve_box and frac > 0.85 and ("trafego", volta) not in self.quali_avisos:
            self.quali_avisos.add(("trafego", volta))
            eu = shm.texto(p.mName)
            perto = []
            n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
            for i in range(n):
                q = d.mParticipantInfo[i]
                if not q.mIsActive or i == tel._jogador_idx(d) or d.mPitModes[i] != 0:
                    continue
                g = tel._gap_entre(eu, shm.texto(q.mName))  # quanto atras dele (fisico, na pista)
                if g is not None and 0 < g < 4:
                    perto.append((g, shm.texto(q.mName)))
            if perto:
                g, nome = min(perto)
                tel.eventos.append(f"[quali] Trafego: {nome} {g:.1f} s a frente ao abrir a volta. Considere abrir espaco.")
            else:
                tel.eventos.append("[quali] Pista livre na frente. Pode abrir a volta.")

    def _quali_fim_volta(self, tel, d, v):
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        tempos = [x for x in d.mFastestLapTimes[:n] if x > 0]
        if not tempos:
            return
        pole = min(tempos)
        j = tel._jogador_idx(d)
        pos = d.mParticipantInfo[j].mRacePosition
        if v.tempo <= pole + 1e-3:
            tel.eventos.append(f"[quali] {_fmt(v.tempo)}: provisoriamente na pole!")
        else:
            tel.eventos.append(f"[quali] {_fmt(v.tempo)}, P{pos}. Faltam {v.tempo - pole:.3f} s para a pole.")

    # ------------------------------------------------------------ treino guiado
    def _ao_mudar_sessao(self, tel, d):
        self.voltas, self.melhor, self.atual, self.feitas = [], None, None, None
        self.quali_avisos.clear()
        self.treino = None
        if d.mSessionState == TREINO and not self.treino_oferecido:
            self.treino_oferecido = True
            tel.eventos.append("[treino] Sessao de treino livre detectada. Ofereca o treino guiado em uma frase: "
                               "3 voltas de referencia, teste de consumo de 5 voltas e simulacao de corrida. "
                               "So comece se o piloto aceitar (ferramenta treino_guiado acao=iniciar).")

    def treino_guiado(self, tel, d, acao):
        if acao == "iniciar":
            if d.mSessionState != TREINO:
                return {"erro": "O treino guiado so funciona em treino livre."}
            self.treino = {"etapa": "referencia", "voltas": [], "consumo": [], "sim": [],
                           "fuel_inicio": None, "alvo_sim": 8}
            return {"ok": True, "plano": [
                "1. Referencia: 3 voltas limpas no seu ritmo de classificacao.",
                "2. Consumo: 5 voltas no ritmo de corrida, medindo litros por volta.",
                "3. Simulacao de corrida: 8 voltas seguidas, medindo ritmo, regularidade e desgaste."],
                "etapa_atual": "referencia"}
        if acao == "parar":
            self.treino = None
            return {"ok": True, "treino_guiado": "parado"}
        if not self.treino:
            return {"treino_guiado": "desligado"}
        return self._resumo_treino()

    def _resumo_treino(self):
        t = self.treino
        r = {"etapa_atual": t["etapa"]}
        if t["voltas"]:
            r["referencia"] = _fmt(min(t["voltas"]))
        if t["consumo"]:
            r["consumo_medio_l"] = round(sum(t["consumo"]) / len(t["consumo"]), 2)
        if t["sim"]:
            r["simulacao"] = {
                "voltas": len(t["sim"]), "media": _fmt(sum(t["sim"]) / len(t["sim"])),
                "desvio_s": round(statistics.pstdev(t["sim"]), 2) if len(t["sim"]) > 1 else None,
                "piora_por_volta_s": round((t["sim"][-1] - t["sim"][0]) / max(1, len(t["sim"]) - 1), 3)
                if len(t["sim"]) > 2 else None,
            }
        return r

    def _treino_volta(self, tel, d, v, boa):
        t = self.treino
        fuel = d.mFuelLevel * d.mFuelCapacity
        if t["etapa"] == "referencia":
            if boa:
                t["voltas"].append(v.tempo)
            if len(t["voltas"]) >= 3:
                t["etapa"], t["fuel_inicio"] = "consumo", fuel
                tel.eventos.append(f"[treino] Referencia feita: {_fmt(min(t['voltas']))}. "
                                   "Agora 5 voltas em ritmo de corrida para medir o consumo.")
        elif t["etapa"] == "consumo":
            if t["fuel_inicio"] is not None and not v.teve_box:
                gasto = t["fuel_inicio"] - fuel
                if 0 < gasto < d.mFuelCapacity * 0.5:
                    t["consumo"].append(gasto)
            t["fuel_inicio"] = fuel
            if len(t["consumo"]) >= 5:
                t["etapa"] = "simulacao"
                med = sum(t["consumo"]) / len(t["consumo"])
                tel.eventos.append(f"[treino] Consumo medio {med:.2f} litros por volta. "
                                   f"Agora a simulacao de corrida: {t['alvo_sim']} voltas seguidas, sem box.")
        elif t["etapa"] == "simulacao":
            if not v.teve_box:
                t["sim"].append(v.tempo)
            if len(t["sim"]) >= t["alvo_sim"]:
                t["etapa"] = "fim"
                s = self._resumo_treino()["simulacao"]
                tel.eventos.append(f"[treino] Simulacao concluida: media {s['media']}, variacao {s['desvio_s']} s, "
                                   f"pneu piorando {s['piora_por_volta_s']} s por volta. Treino guiado completo.")
