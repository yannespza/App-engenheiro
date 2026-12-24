"""Setores (seus e dos rivais), punicoes, motivo das bandeiras e carro de seguranca (v0.16).

- Setores: guarda S1/S2/S3 de cada volta de cada carro e compara a media das ultimas 3 voltas limpas.
  Avisa em que setor atacar o carro da frente ou se defender do de tras.
- Punicoes: drive-through e stop-and-go, suas e dos rivais (mPitSchedules).
- Bandeiras: motivo (carro rodou, batida, carro parado) e quem esta parado logo a frente.

Roda dentro do lock da Telemetria.
"""
import ams2_shm as shm

CORRIDA, CORRENDO = 5, 2
PUNICOES = {5: "drive-through", 6: "stop-and-go"}
MOTIVOS = {1: "um carro bateu ou rodou sozinho", 2: "batida entre carros", 3: "carro parado ou lento na pista"}
BANDEIRA_PILOTO = {
    8: "[bandeira] Bandeira preta e branca para voce: advertencia por conduta. Mais uma e pode vir punicao.",
    9: "[bandeira] Bandeira preta com circulo laranja para voce: o carro tem problema mecanico, precisa ir ao box.",
    10: "[bandeira] Bandeira preta para voce: desclassificado.",
}
SAFETY = {
    1: "[bandeira] Bandeira amarela em toda a pista. Mantenha posicao, sem ultrapassar.",
    2: "[bandeira] Amarela geral: boxes fechados por enquanto.",
    3: "[bandeira] Amarela geral: boxes abertos para quem esta na volta do lider. Lembre da estrategia de parada.",
    4: "[bandeira] Amarela geral: boxes abertos para todos. Parar agora custa menos tempo.",
    6: "[bandeira] Ultima volta de amarela geral. Aqueca pneus e freios para a relargada.",
    7: "[bandeira] Vai relargar agora.",
}


def _media(v):
    return sum(v) / len(v) if v else None


class Setores:
    def __init__(self):
        self.limpar()

    def limpar(self):
        self.carros = {}      # nome -> {"feitas", "s1", "s2", "box", "pend", "voltas": [(n, s1, s2, s3, limpa)]}
        self.tick = -1e9
        self.minha_volta = None
        self.avisado = {}     # (nome, lado) -> volta do ultimo aviso
        self.punicoes = None  # nome -> codigo do mPitSchedules (so 5 e 6)
        self.pun_cand = {}
        self.cor_minha = None
        self.amarela_desde = None
        self.amarela_dita = -1e9
        self.fcy = None

    # ------------------------------------------------------------ por tick
    def atualizar(self, tel, d, agora):
        if d.mGameState != 2 or agora - self.tick < 0.2:
            return
        self.tick = agora
        j = tel._jogador_idx(d)
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        for i in range(n):
            p = d.mParticipantInfo[i]
            if p.mIsActive:
                self._carro(d, i, shm.texto(p.mName), p, agora)
        self._punicoes(tel, d, j, n)
        self._bandeiras(tel, d, j, n, agora)
        volta = d.mParticipantInfo[j].mLapsCompleted
        eu = self.carros.get(shm.texto(d.mParticipantInfo[j].mName))
        if self.minha_volta is None:
            self.minha_volta = volta
        elif volta != self.minha_volta and eu and not eu["pend"]:  # espera os setores da volta fecharem
            self.minha_volta = volta
            if d.mSessionState == CORRIDA and d.mRaceState == CORRENDO and d.mPitMode == 0:
                self._ataque_defesa(tel, d, volta)

    def _carro(self, d, i, nome, p, agora):
        c = self.carros.get(nome)
        if c is None:
            self.carros[nome] = {"feitas": p.mLapsCompleted, "s1": -1.0, "s2": -1.0, "box": True,
                                 "pend": None, "voltas": []}  # 1a volta vista pela metade: nao conta como limpa
            return
        if p.mLapsCompleted != c["feitas"]:
            if p.mLapsCompleted == c["feitas"] + 1:
                # o tempo da volta pode chegar uma leitura depois: fecha com 0,5 s de atraso
                c["pend"] = (p.mLapsCompleted, c["s1"], c["s2"], c["box"], agora)
            if c["s1"] > 3 and p.mLapsCompleted != c["feitas"] + 1:
                c["aberta"] = (c["s1"], c["s2"])
            c["feitas"] = p.mLapsCompleted
            c["box"] = d.mPitModes[i] != 0
        elif d.mPitModes[i] != 0:
            c["box"] = True
        s1, s2 = d.mCurrentSector1Times[i], d.mCurrentSector2Times[i]
        if c["s1"] > 3 and s1 <= 3 and not c["pend"]:
            c["aberta"] = (c["s1"], c["s2"])    # voltou para a garagem no meio da volta
        c["s1"], c["s2"] = s1, s2
        if c["pend"] and agora - c["pend"][4] >= 0.5:
            volta, s1, s2, box, _ = c["pend"]
            c["pend"] = c["aberta"] = None
            s3 = d.mLastLapTimes[i] - s1 - s2
            if s1 > 3 and s2 > 3 and s3 > 3:
                # largada parada e box distorcem os setores
                c["voltas"].append((volta, s1, s2, s3, not box and volta > 1))
                del c["voltas"][:-20]

    # ------------------------------------------------------------ setores
    def _medias(self, nome, k=3):
        c = self.carros.get(nome)
        if not c:
            return None, 0
        v = [x for x in c["voltas"] if x[4]][-k:]
        return ([_media([x[s] for x in v]) for s in (1, 2, 3)] if v else None), len(v)

    def delta(self, eu, rival):
        """[S1, S2, S3] = meu tempo medio - o dele (+ = eu perco), e o minimo de voltas usado."""
        a, na = self._medias(eu)
        b, nb = self._medias(rival)
        if not a or not b:
            return None, 0
        return [round(x - y, 2) for x, y in zip(a, b)], min(na, nb)

    def _ataque_defesa(self, tel, d, volta):
        carros = tel._carros(d)
        k = next((i for i, c in enumerate(carros) if c["e_voce"]), None)
        if k is None:
            return
        eu = carros[k]["piloto"]
        for idx, lado in ((k - 1, "frente"), (k + 1, "tras")):
            if not 0 <= idx < len(carros) or carros[idx]["no_box"] != "pista":
                continue
            r = carros[idx]
            g = tel._gap_entre(eu, r["piloto"]) if lado == "frente" else tel._gap_entre(r["piloto"], eu)
            if g is None or not 0 < g < (2.5 if lado == "frente" else 1.5):
                continue
            if volta - self.avisado.get((r["piloto"], lado), -99) < 5:
                continue
            dl, n = self.delta(eu, r["piloto"])
            if not dl or n < 2:
                continue
            s = min(range(3), key=lambda x: dl[x]) if lado == "frente" else max(range(3), key=lambda x: dl[x])
            if lado == "frente" and dl[s] <= -0.1:
                pior = max(range(3), key=lambda x: dl[x])
                extra = f" Ele e melhor no setor {pior + 1}." if dl[pior] >= 0.1 else ""
                txt = (f"[setor] {r['piloto']} a frente, gap {g:.1f} s: voce e {-dl[s]:.1f} s mais rapido no setor "
                       f"{s + 1}, e ali que da para atacar.{extra}")
            elif lado == "tras" and dl[s] >= 0.1:
                txt = (f"[setor] {r['piloto']} atras, gap {g:.1f} s: ele e {dl[s]:.1f} s mais rapido no setor "
                       f"{s + 1}, defenda ali.")
            else:
                continue
            self.avisado[(r["piloto"], lado)] = volta
            tel.eventos.append(txt)
            return  # um por volta

    def consulta(self, tel, d, referencia="frente", posicao=None):
        carros = tel._carros(d)
        k = next((i for i, c in enumerate(carros) if c["e_voce"]), None)
        if k is None:
            return {"erro": "Nao achei o seu carro na lista."}
        eu = carros[k]
        alvo = None
        if referencia == "frente" and k > 0:
            alvo = carros[k - 1]
        elif referencia == "tras" and k + 1 < len(carros):
            alvo = carros[k + 1]
        elif referencia == "lider" and k > 0:
            alvo = carros[0]
        elif referencia == "posicao" and posicao:
            alvo = next((c for c in carros if c["posicao"] == posicao and not c["e_voce"]), None)
        r = {}
        voltas = self.carros.get(eu["piloto"], {}).get("voltas", [])
        if voltas:
            r["sua_ultima_volta_setores"] = [round(x, 3) for x in voltas[-1][1:4]]
        c = self.carros.get(eu["piloto"], {})
        if c.get("s1", -1) > 3:
            r["volta_em_andamento"] = {"setor_1": round(c["s1"], 3), **({"setor_2": round(c["s2"], 3)} if c["s2"] > 3 else {})}
        elif c.get("aberta"):
            s1, s2 = c["aberta"]
            r["ultima_volta_nao_terminada"] = {"setor_1": round(s1, 3), **({"setor_2": round(s2, 3)} if s2 > 3 else {})}
        # os seus melhores setores e os melhores da sessao
        campos = (d.mFastestSector1Times, d.mFastestSector2Times, d.mFastestSector3Times)
        meus = [c[eu["idx"]] for c in campos]
        if all(x > 0 for x in meus):
            r["seus_melhores_setores"] = [round(x, 3) for x in meus]
            r["sua_volta_ideal_s"] = round(sum(meus), 3)
            sessao = []
            for s, campo in enumerate(campos):
                t = [(campo[c["idx"]], c["piloto"]) for c in carros if campo[c["idx"]] > 0]
                m, nome = min(t)
                sessao.append({"setor": s + 1, "melhor_da_sessao": round(m, 3), "de": nome,
                               "voce_perde_s": round(meus[s] - m, 3)})
            r["contra_a_sessao"] = sessao
        if alvo:
            dl, n = self.delta(eu["piloto"], alvo["piloto"])
            if dl:
                r["contra"] = {
                    "piloto": alvo["piloto"], "posicao": alvo["posicao"], "voltas_comparadas": n,
                    "setores": [{"setor": s + 1, "voce_perde_s" if x > 0 else "voce_ganha_s": abs(x)}
                                for s, x in enumerate(dl)]}
            else:
                r["contra"] = {"piloto": alvo["piloto"], "obs": "ainda sem uma volta limpa dos dois para comparar"}
        if not r:
            return {"erro": "Ainda nao tenho setores: preciso de uma volta completa."}
        return r

    # ------------------------------------------------------------ punicoes
    def _punicoes(self, tel, d, j, n):
        agora_pun = {}
        for i in range(n):
            p = d.mParticipantInfo[i]
            if p.mIsActive:
                v = d.mPitSchedule if i == j else d.mPitSchedules[i]
                agora_pun[shm.texto(p.mName)] = (v if v in PUNICOES else 0, p.mRacePosition, i == j)
        if self.punicoes is None:
            self.punicoes = {k: v[0] for k, v in agora_pun.items()}
            return
        minha = d.mParticipantInfo[j].mRacePosition
        for nome, (v, pos, sou_eu) in agora_pun.items():
            antes = self.punicoes.get(nome, 0)
            if v == antes:
                self.pun_cand.pop(nome, None)
                continue
            # precisa aparecer em duas leituras seguidas
            if self.pun_cand.get(nome) != v:
                self.pun_cand[nome] = v
                continue
            self.pun_cand.pop(nome, None)
            self.punicoes[nome] = v
            if d.mSessionState != CORRIDA or not v:
                continue
            if sou_eu:
                tel.eventos.append(f"[punicao] Voce recebeu um {PUNICOES[v]}. Diga para cumprir logo, "
                                   "sem passar do limite de velocidade no box.")
            elif minha and pos and abs(pos - minha) <= 3:
                lado = "a sua frente" if pos < minha else "atras de voce"
                tel.eventos.append(f"[punicao] {nome} (P{pos}, {lado}) recebeu um {PUNICOES[v]}. "
                                   + ("Nao precisa arriscar a ultrapassagem." if pos < minha else "Menos pressao atras."))

    # ------------------------------------------------------------ bandeiras
    def _parado_a_frente(self, d, j, n):
        pista = d.mTrackLength or 0
        if pista <= 0:
            return None
        eu = d.mParticipantInfo[j].mCurrentLapDistance
        achados = []
        for i in range(n):
            p = d.mParticipantInfo[i]
            if i == j or not p.mIsActive or d.mPitModes[i] != 0 or d.mSpeeds[i] > 10:
                continue
            if d.mRaceStates[i] in (3, 4, 5, 6) or (d.mSessionState == CORRIDA and d.mRaceStates[i] != CORRENDO):
                continue
            dist = (p.mCurrentLapDistance - eu) % pista
            if 0 < dist < min(1500, pista / 2):
                achados.append((dist, shm.texto(p.mName)))
        return min(achados) if achados else None

    def _bandeiras(self, tel, d, j, n, agora):
        cor = d.mHighestFlagColour
        if cor != self.cor_minha:
            if self.cor_minha is not None and cor in BANDEIRA_PILOTO:
                tel.eventos.append(BANDEIRA_PILOTO[cor])
            self.cor_minha = cor
        # amarela: o spotter ja falou a cor; aqui vai o motivo, se durar 1 s
        if cor in (6, 7) and d.mSpeed > 10 and d.mPitMode == 0:
            if self.amarela_desde is None:
                self.amarela_desde = agora
            elif agora - self.amarela_desde >= 1 and agora - self.amarela_dita > 60:
                parado = self._parado_a_frente(d, j, n)
                motivo = MOTIVOS.get(d.mHighestFlagReason)
                if parado:
                    self.amarela_dita = agora
                    tel.eventos.append(f"[bandeira] Amarela: {parado[1]} parado uns {round(parado[0], -1):.0f} m a frente"
                                       + (f" ({motivo})." if motivo else "."))
                elif motivo:
                    self.amarela_dita = agora
                    tel.eventos.append(f"[bandeira] Motivo da amarela: {motivo}.")
        else:
            self.amarela_desde = None
        # amarela geral / carro de seguranca
        fcy = d.mYellowFlagState
        if fcy != self.fcy:
            if self.fcy is not None and d.mSessionState == CORRIDA and fcy in SAFETY:
                tel.eventos.append(SAFETY[fcy])
            self.fcy = fcy

    def situacao(self, tel, d):
        j = tel._jogador_idx(d)
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        r = {"sua_bandeira": shm.nome_enum(shm.FLAG_COLOURS, d.mHighestFlagColour),
             "motivo": MOTIVOS.get(d.mHighestFlagReason),
             "sua_punicao": PUNICOES.get(d.mPitSchedule)}
        punidos, bandeiras = [], []
        for i in range(n):
            p = d.mParticipantInfo[i]
            if i == j or not p.mIsActive:
                continue
            nome = f"P{p.mRacePosition} {shm.texto(p.mName)}"
            if d.mPitSchedules[i] in PUNICOES:
                punidos.append(f"{nome}: {PUNICOES[d.mPitSchedules[i]]}")
            if d.mHighestFlagColours[i] in (8, 9, 10):
                bandeiras.append(f"{nome}: {shm.nome_enum(shm.FLAG_COLOURS, d.mHighestFlagColours[i])}")
        r["rivais_punidos"] = punidos[:10]
        r["rivais_com_bandeira"] = bandeiras[:10]
        parado = self._parado_a_frente(d, j, n)
        if parado and d.mSpeed > 10:
            r["carro_parado_a_frente"] = f"{parado[1]}, a {parado[0]:.0f} m"
        r["amarela_geral"] = d.mYellowFlagState > 0
        return r
