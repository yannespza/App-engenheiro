"""Leitura da corrida em volta do jogador: historico por carro, radio espontaneo
e conta de estrategia (perda no box, posicao na volta do box, undercut, melhor volta).

Tudo aqui roda dentro do lock da Telemetria (chamado de _atualizar e das consultas).
"""
import time

import ams2_shm as shm

PERDA_BOX_PADRAO_S = 25.0
PIT_PISTA, PIT_ENTRANDO, PIT_NO_BOX, PIT_SAINDO, PIT_GARAGEM = 0, 1, 2, 3, 4
SESSAO_CORRIDA = 5
CORRENDO = 2
FIM_STATES = {3, 4, 5, 6}  # terminou, desclassificado, abandonou, dnf


def _mediana(v):
    v = sorted(v)
    n = len(v)
    if not n:
        return None
    return v[n // 2] if n % 2 else (v[n // 2 - 1] + v[n // 2]) / 2


class Historico:
    def __init__(self):
        self.limpar()

    def limpar(self):
        self.carros = {}        # nome -> {"voltas": [(n, tempo, teve_box)], "feitas", "box_nesta", "pit", "pos", "estado"}
        self.perdas_box = []    # segundos perdidos em paradas observadas
        self.gaps = {}          # nome -> [(volta_do_jogador, gap_s)]  (+ = ele atras de mim)
        self.stint_inicio = 0   # volta do jogador em que o stint atual comecou
        self.voltas_jog = []    # [(n, tempo, teve_box)] do jogador
        self.chuva = 0.0
        self.chuva_t = None
        self.chuva_estado = None
        self.chuva_cand = None
        self.chuva_avisos = {}
        self.pos_jog = None
        self.t_pos = 0.0
        self.avisados = set()
        self.ultimo_tick = 0.0
        self.box_jog_nesta = False

    # ------------------------------------------------------------ atualizacao
    def atualizar(self, tel, d, agora):
        """Chamado a cada leitura; o trabalho pesado so 4x por segundo."""
        if agora - self.ultimo_tick < 0.25:
            return
        self.ultimo_tick = agora
        j = tel._jogador_idx(d)
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        corrida = d.mSessionState == SESSAO_CORRIDA
        eventos = []
        for i in range(n):
            p = d.mParticipantInfo[i]
            if not p.mIsActive:
                continue
            nome = shm.texto(p.mName)
            c = self.carros.get(nome)
            pit = d.mPitModes[i]
            if c is None:
                c = self.carros[nome] = {"voltas": [], "feitas": p.mLapsCompleted, "box_nesta": pit != PIT_PISTA,
                                         "pit": pit, "pos": p.mRacePosition, "estado": d.mRaceStates[i]}
                continue
            if pit != PIT_PISTA:
                c["box_nesta"] = True
            # volta completada por esse carro
            if p.mLapsCompleted != c["feitas"]:
                if p.mLapsCompleted == c["feitas"] + 1 and d.mLastLapTimes[i] > 0:
                    c["voltas"].append((p.mLapsCompleted, d.mLastLapTimes[i], c["box_nesta"]))
                    c["voltas"] = c["voltas"][-30:]
                    self._medir_perda_box(c)
                c["feitas"] = p.mLapsCompleted
                c["box_nesta"] = pit != PIT_PISTA
            # radio: entrada e saida de box dos rivais proximos
            if i != j and corrida and pit != c["pit"]:
                if pit == PIT_ENTRANDO and c["pit"] == PIT_PISTA:
                    eventos.append(("box_rival", nome, p.mRacePosition))
                elif pit == PIT_PISTA and c["pit"] in (PIT_SAINDO, PIT_NO_BOX):
                    eventos.append(("saiu_box", nome, p.mRacePosition))
            # abandono
            est = d.mRaceStates[i]
            if i != j and corrida and est in FIM_STATES - {3} and c["estado"] not in FIM_STATES:
                eventos.append(("abandono", nome, c["pos"]))
            c["pit"], c["estado"], c["pos"] = pit, est, p.mRacePosition

        self._jogador(tel, d, j, agora, corrida, eventos)
        if eventos:
            self._radio(tel, d, j, eventos)

    def _medir_perda_box(self, c):
        """Perda no box = (voltas com box) - (volta normal mediana) daquele carro."""
        v = c["voltas"]
        if len(v) < 2 or v[-1][2]:
            return  # ainda dentro da parada
        # sequencia de voltas com box que acabou de terminar
        k = len(v) - 2
        bloco = []
        while k >= 0 and v[k][2]:
            bloco.append(v[k][1])
            k -= 1
        if not bloco:
            return
        normais = [t for (_, t, b) in v if not b]
        med = _mediana(normais[-8:])
        if not med:
            return
        perda = sum(bloco) - med * len(bloco)
        if 8 < perda < 90:  # descarta stop-and-go estranho, bandeira etc.
            self.perdas_box.append(perda)
            self.perdas_box = self.perdas_box[-10:]

    def _jogador(self, tel, d, j, agora, corrida, eventos):
        p = d.mParticipantInfo[j]
        nome = shm.texto(p.mName)
        c = self.carros.get(nome)
        # stint: zera quando sai do box
        if d.mPitMode != PIT_PISTA:
            self.box_jog_nesta = True
        if c and c["voltas"] and (not self.voltas_jog or self.voltas_jog[-1][0] != c["voltas"][-1][0]):
            self.voltas_jog.append(c["voltas"][-1])
            volta_n = c["voltas"][-1][0]
            if c["voltas"][-1][2]:
                self.stint_inicio = volta_n
            self._por_volta(tel, d, j, volta_n, corrida)
        # chuva
        # A densidade de chuva do AMS2 oscila muito numa chuva fraca (sobe e desce a cada segundo).
        # Usa media movel (~20 s) + estado que precisa se manter 45 s + no maximo um aviso igual a cada 10 min.
        chuva = d.mRainDensity
        dt = min(1.0, max(0.0, agora - self.chuva_t)) if self.chuva_t else 0.0
        self.chuva_t = agora
        self.chuva = chuva if self.chuva_estado is None else self.chuva + (chuva - self.chuva) * min(1.0, dt / 20.0)
        m = self.chuva
        est = self.chuva_estado or "seco"
        if est == "seco":
            novo = "forte" if m >= 0.4 else ("chuva" if m >= 0.06 else "seco")
        elif est == "chuva":
            novo = "forte" if m >= 0.45 else ("seco" if m < 0.02 else "chuva")
        else:
            novo = "seco" if m < 0.02 else ("chuva" if m < 0.3 else "forte")
        if self.chuva_estado is None:
            self.chuva_estado = novo  # estado inicial: nao avisa
        elif novo == est:
            self.chuva_cand = None
        else:
            if not self.chuva_cand or self.chuva_cand[0] != novo:
                self.chuva_cand = (novo, agora)
            elif agora - self.chuva_cand[1] >= 45:
                self.chuva_estado, self.chuva_cand = novo, None
                tipo = {"seco": "chuva_parou", "chuva": "chuva_comecou", "forte": "chuva_forte"}[novo]
                if novo == "chuva" and est == "forte":
                    tipo = None  # so diminuiu; nao avisa
                if tipo and agora - self.chuva_avisos.get(tipo, -1e9) >= 600:
                    self.chuva_avisos[tipo] = agora
                    eventos.append((tipo, m))
        # posicao (corrida, depois da 1a volta, com 8 s de folga para nao narrar briga)
        pos = p.mRacePosition
        if self.pos_jog is None:
            self.pos_jog, self.t_pos = pos, agora
        elif pos != self.pos_jog and agora - self.t_pos > 8:
            if corrida and p.mLapsCompleted >= 1 and d.mPitMode == PIT_PISTA and pos:
                eventos.append(("posicao", self.pos_jog, pos))
            self.pos_jog, self.t_pos = pos, agora
        elif pos == self.pos_jog:
            self.t_pos = agora

    def _por_volta(self, tel, d, j, volta_n, corrida):
        """Ao completar uma volta: guarda gaps e checa tendencias."""
        carros = tel._carros(d)
        eu = next((c for c in carros if c["e_voce"]), None)
        if not eu:
            return
        k = carros.index(eu)
        for c in carros[max(0, k - 3):k + 4]:
            if c is eu:
                continue
            if c["posicao"] > eu["posicao"]:
                g = tel._gap_entre(c["piloto"], eu["piloto"])
            else:
                g = tel._gap_entre(eu["piloto"], c["piloto"])
                g = -g if g is not None else None
            if g is not None:
                h = self.gaps.setdefault(c["piloto"], [])
                h.append((volta_n, g))
                del h[:-12]
        if not corrida:
            return
        ev = []
        # pressao de quem vem atras / alcancando o da frente
        for c, lado in ((carros[k + 1] if k + 1 < len(carros) else None, "tras"),
                        (carros[k - 1] if k > 0 else None, "frente")):
            if not c or c["no_box"] != "pista":
                continue
            ritmo, gap = self.tendencia(c["piloto"])
            if ritmo is None or gap is None:
                continue
            chave = ("tendencia", lado, c["piloto"], volta_n // 3)
            if lado == "tras" and 0 < gap < 3.0 and ritmo < -0.25 and chave not in self.avisados:
                self.avisados.add(chave)
                ev.append(f"{c['piloto']} (P{c['posicao']}, atras) esta tirando {abs(ritmo):.1f} s por volta. "
                          f"Gap agora {gap:.1f} s.")
            if lado == "frente" and -4.0 < gap < 0 and ritmo > 0.25 and chave not in self.avisados:
                self.avisados.add(chave)
                ev.append(f"Voce esta tirando {ritmo:.1f} s por volta de {c['piloto']} (P{c['posicao']}, a frente). "
                          f"Gap {abs(gap):.1f} s.")
        # volta mais rapida
        t = d.mLastLapTime
        if t > 0 and not d.mLapsInvalidated[j]:
            melhores = [x for x in d.mFastestLapTimes[:max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))] if x > 0]
            if melhores and t <= min(melhores) + 1e-3 and ("vmr", volta_n) not in self.avisados:
                self.avisados.add(("vmr", volta_n))
                ev.append(f"Volta mais rapida da corrida: {tel_fmt(t)}.")
            elif d.mPersonalFastestLapTime > 0 and abs(t - d.mPersonalFastestLapTime) < 1e-3 and len(self.voltas_jog) > 2:
                ev.append(f"Sua melhor volta: {tel_fmt(t)}.")
        # voltas restantes
        rest = tel._voltas_restantes(d)
        if rest in (5, 1) and ("faltam", rest) not in self.avisados:
            self.avisados.add(("faltam", rest))
            ev.append("Ultima volta." if rest == 1 else "Faltam 5 voltas.")
        # janela de box (combustivel nao chega ao fim)
        try:
            plano = tel._plano_sem_lock(d)
        except Exception:
            plano = None
        if plano and not plano.get("da_pra_terminar_sem_parar") and plano.get("ultima_volta_possivel_sem_parar"):
            ultima = plano["ultima_volta_possivel_sem_parar"]
            if ultima - volta_n <= 3 and ("janela", self.stint_inicio) not in self.avisados:
                self.avisados.add(("janela", self.stint_inicio))
                ev.append(f"Janela de box: o combustivel da ate o fim da volta {ultima}. "
                          f"Ofereca a analise de estrategia se o piloto quiser.")
        tel.eventos.extend(ev)

    def _radio(self, tel, d, j, eventos):
        carros = tel._carros(d)
        eu = next((c for c in carros if c["e_voce"]), None)
        minha = eu["posicao"] if eu else None
        for e in eventos:
            tipo = e[0]
            if tipo in ("box_rival", "saiu_box", "abandono"):
                nome, pos = e[1], e[2]
                if not minha or not pos or abs(pos - minha) > 3:
                    continue
                lado = "a sua frente" if pos < minha else "atras de voce"
                if tipo == "box_rival":
                    tel.eventos.append(f"{nome} (P{pos}, {lado}) entrou no box.")
                elif tipo == "saiu_box":
                    tel.eventos.append(f"{nome} saiu do box em P{pos}, {lado}.")
                else:
                    tel.eventos.append(f"{nome} (era P{pos}) abandonou.")
            elif tipo == "chuva_comecou":
                tel.eventos.append("Comecou a chover na pista.")
            elif tipo == "chuva_forte":
                tel.eventos.append("A chuva apertou. Considere pneu de chuva.")
            elif tipo == "chuva_parou":
                tel.eventos.append("A chuva parou; a pista vai secar.")
            elif tipo == "posicao":
                antes, agora = e[1], e[2]
                tel.eventos.append(("Ganhou posicao" if agora < antes else "Perdeu posicao") + f": agora P{agora}.")

    # ------------------------------------------------------------ consultas
    def tendencia(self, nome):
        """(variacao do gap por volta, gap atual). Gap + = ele atras de mim.
        Variacao negativa com gap + = ele esta chegando."""
        h = self.gaps.get(nome) or []
        if len(h) < 3:
            return None, (h[-1][1] if h else None)
        ult = h[-4:]
        dv = (ult[-1][1] - ult[0][1]) / max(1, ult[-1][0] - ult[0][0])
        return round(dv, 2), ult[-1][1]

    def perda_box(self, padrao=None):
        if self.perdas_box:
            return round(_mediana(self.perdas_box), 1), "medida"
        return (padrao or PERDA_BOX_PADRAO_S), "estimada"

    def degradacao(self):
        """Quanto seu tempo de volta piora por volta neste stint (s/volta) e idade do pneu."""
        voltas = [(n, t) for (n, t, b) in self.voltas_jog if n > self.stint_inicio + 1 and not b]
        idade = (self.voltas_jog[-1][0] - self.stint_inicio) if self.voltas_jog else 0
        if len(voltas) < 4:
            return None, idade
        voltas = voltas[-10:]
        # regressao linear simples, ignorando voltas muito fora (erro, trafego)
        med = _mediana([t for _, t in voltas])
        voltas = [(n, t) for n, t in voltas if abs(t - med) < 1.5]
        if len(voltas) < 4:
            return None, idade
        xs = [n for n, _ in voltas]
        ys = [t for _, t in voltas]
        mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
        den = sum((x - mx) ** 2 for x in xs)
        if den == 0:
            return None, idade
        inc = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
        return round(inc, 3), idade


def tel_fmt(seg):
    m, s = divmod(seg, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


def estrategia(tel, d, hist, perda_padrao=None):
    """Conta de estrategia para o engenheiro explicar."""
    carros = tel._carros(d)
    eu = next((c for c in carros if c["e_voce"]), None)
    if not eu:
        return {"erro": "Nao achei o seu carro na lista."}
    k = carros.index(eu)
    perda, origem = hist.perda_box(perda_padrao)
    r = {"posicao": eu["posicao"], "perda_no_box_s": perda, "perda_no_box_origem": origem}

    # posicao se parar agora: quem esta atras a menos que a perda passa na frente
    passam = []
    atras = []
    for c in carros[k + 1:]:
        g = tel._gap_entre(c["piloto"], eu["piloto"])
        if g is None or c["no_box"] != "pista":
            continue
        atras.append((c, g))
        if g < perda:
            passam.append(c)
    pos_volta = eu["posicao"] + len(passam)
    r["se_parar_agora"] = {
        "volta_em_posicao": pos_volta,
        "carros_que_passam": [f"P{c['posicao']} {c['piloto']}" for c in passam][:8],
    }
    # quem fica imediatamente a frente/atras na saida do box
    frente_saida = max(((c, g) for c, g in atras if g < perda), key=lambda x: x[1], default=None)
    tras_saida = min(((c, g) for c, g in atras if g >= perda), key=lambda x: x[1], default=None)
    if frente_saida:
        r["se_parar_agora"]["sai_atras_de"] = f"{frente_saida[0]['piloto']} por ~{perda - frente_saida[1]:.1f} s"
    if tras_saida:
        r["se_parar_agora"]["sai_a_frente_de"] = f"{tras_saida[0]['piloto']} por ~{tras_saida[1] - perda:.1f} s"

    # pneu e undercut contra o carro da frente
    deg, idade = hist.degradacao()
    r["voltas_no_pneu"] = idade
    if deg is not None:
        r["seu_tempo_piora_por_volta_s"] = deg
        ganho = max(0.0, deg * idade)
        r["ganho_estimado_pneu_novo_1a_volta_s"] = round(ganho, 1)
        if k > 0:
            frente = carros[k - 1]
            g = tel._gap_entre(eu["piloto"], frente["piloto"])
            if g is not None:
                r["undercut_no_da_frente"] = {
                    "piloto": frente["piloto"], "gap_s": g,
                    "provavel": ganho > g + 0.5,
                    "obs": "estimativa: compara o ganho do pneu novo na volta de saida com o gap",
                }

    # melhor volta pra parar (dentro da janela de combustivel), buscando ar limpo
    plano = tel._plano_sem_lock(d)
    volta_agora = d.mParticipantInfo[tel._jogador_idx(d)].mCurrentLap
    if isinstance(plano, dict) and "erro" not in plano:
        r["combustivel"] = {k2: plano[k2] for k2 in ("da_pra_terminar_sem_parar", "ultima_volta_possivel_sem_parar",
                                                    "falta_para_o_fim_litros") if k2 in plano}
        if not plano.get("da_pra_terminar_sem_parar") and plano.get("ultima_volta_possivel_sem_parar"):
            ultima = int(plano["ultima_volta_possivel_sem_parar"])
            opcoes = []
            for v in range(volta_agora, min(ultima, volta_agora + 15) + 1):
                n_volta = v - volta_agora
                folga = 99.0
                perde = 0
                for c, g in atras:
                    ritmo, _ = hist.tendencia(c["piloto"])
                    g_fut = g + (ritmo or 0.0) * n_volta
                    folga = min(folga, abs(g_fut - perda))
                    if g_fut < perda:
                        perde += 1
                opcoes.append({"volta": v, "posicoes_perdidas": perde, "folga_trafego_s": round(folga, 1)})
            if opcoes:
                melhor = max(opcoes, key=lambda o: (-o["posicoes_perdidas"], min(o["folga_trafego_s"], 3.0), -o["volta"]))
                r["janela"] = {"de": volta_agora, "ate": ultima, "melhor_volta": melhor["volta"],
                               "opcoes": opcoes[:10],
                               "obs": "melhor = perde menos posicoes e sai com mais folga do trafego"}
    return r
