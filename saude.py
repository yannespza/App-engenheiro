"""Saude do carro, acerto, modo economia e metas durante a corrida (v0.12).

- Alertas: superaquecimento (agua, oleo, freios), dano novo (asa, motor, suspensao, freio)
  com sugestao de reparo, e desgaste de pneu em degraus.
- Acerto: junta as temperaturas de pneu (dentro/meio/fora), pressoes, freios e altura da ultima volta
  e devolve dados + sugestoes para o sintoma que o piloto descreve. O piloto aplica no box.
- Modo economia: meta de litros por volta para chegar ao fim; avisa a cada volta se esta acima.
- Metas: "tres voltas abaixo de 1:32", "chegar a 1 s do carro da frente em 5 voltas", etc.

Roda dentro do lock da Telemetria.
"""
import ams2_shm as shm

CORRIDA = 5
POS = ["DE", "DD", "TE", "TD"]


def _c(v):
    """Kelvin -> Celsius quando o valor veio em Kelvin."""
    return v - 273.15 if v > 200 else v


def _fmt(seg):
    m, s = divmod(seg, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


SINTOMAS = {
    "saindo_de_frente": {
        "entrada": ["mais asa dianteira (ou menos traseira)", "barra estabilizadora dianteira mais mole",
                    "distribuicao de freio um pouco mais para tras"],
        "meio": ["barra dianteira mais mole ou traseira mais dura", "mais camber negativo na frente se o pneu de fora esquenta na borda externa",
                 "pressao dianteira um pouco menor"],
        "saida": ["diferencial com menos travamento na aceleracao (power)", "mola traseira mais dura ou altura traseira maior",
                  "mais asa dianteira"],
    },
    "saindo_de_traseira": {
        "entrada": ["distribuicao de freio mais para frente", "diferencial com mais travamento na desaceleracao (coast)",
                    "barra traseira mais mole"],
        "meio": ["barra traseira mais mole ou dianteira mais dura", "mais asa traseira", "pressao traseira um pouco menor"],
        "saida": ["diferencial com mais travamento na aceleracao (power) ou mais preload", "mola traseira mais mole",
                  "mais asa traseira", "aceleracao mais progressiva"],
    },
    "freio_travando": {
        "": ["menos pressao de freio", "distribuicao para tras se trava a frente, para frente se trava atras",
             "dutos de freio mais abertos se a temperatura passa de ~800 graus"],
    },
    "sem_velocidade_de_reta": {
        "": ["menos asa (dianteira e traseira juntas para manter o equilibrio)", "relacao de marcha mais longa se bate o limitador",
             "altura um pouco menor"],
    },
    "carro_quicando": {
        "": ["altura maior ou molas mais duras", "batente (bump stop) mais macio", "amortecedor de compressao rapida mais mole"],
    },
}


class Saude:
    def __init__(self):
        self.economia = None   # {"meta": l/volta}
        self.metas = []
        self.limpar()

    def limpar(self):
        self.feitas = None
        self.avisos = {}       # chave -> ultimo instante
        self.danos = None
        self.desgaste_avisado = set()
        self.acum = None       # medias da volta atual
        self.ultima_volta = None
        self.fuel_inicio = None
        self.consumo_ult = None
        self.metas = []
        self.economia = None

    # ------------------------------------------------------------ por tick
    def atualizar(self, tel, d, agora):
        if d.mGameState != 2:
            return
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
            self.acum = None
        if d.mSpeed > 15 and d.mPitMode == 0:
            self._acumular(d)
        self._temperaturas(tel, d, agora)
        self._dano(tel, d)

    def _avisar(self, tel, chave, texto, agora, intervalo=90):
        if agora - self.avisos.get(chave, -1e9) >= intervalo:
            self.avisos[chave] = agora
            tel.eventos.append(texto)

    def _temperaturas(self, tel, d, agora):
        agua, oleo = d.mWaterTempCelsius, d.mOilTempCelsius
        if agua > 112:
            self._avisar(tel, "agua", f"[carro] Agua do motor a {agua:.0f} graus, superaquecendo. "
                         "Saia do vacuo para pegar ar limpo e alivie no fim das retas.", agora)
        if oleo > 140:
            self._avisar(tel, "oleo", f"[carro] Oleo a {oleo:.0f} graus, alto. Troque de marcha mais cedo por umas voltas.", agora)
        freios = [d.mBrakeTempCelsius[t] for t in range(4)]
        quente = max(range(4), key=lambda t: freios[t])
        if freios[quente] > 950:
            self._avisar(tel, "freio", f"[carro] Freio {POS[quente]} a {freios[quente]:.0f} graus. "
                         "Alivie a pressao no fim das freadas ou abra o duto no proximo box.", agora, 120)

    def _dano(self, tel, d):
        atual = {"asa": d.mAeroDamage, "motor": d.mEngineDamage,
                 "suspensao": max(d.mSuspensionDamage[t] for t in range(4)),
                 "freio": max(d.mBrakeDamage[t] for t in range(4))}
        if self.danos is None:
            self.danos = atual
            return
        novos = {k: v for k, v in atual.items() if v - self.danos.get(k, 0) >= 0.05}
        if novos:
            self.danos = atual
            partes = ", ".join(f"{k} {v * 100:.0f}%" for k, v in novos.items())
            grave = atual["asa"] >= 0.25 or atual["suspensao"] >= 0.2 or atual["motor"] >= 0.3
            conselho = ("Vale considerar parar para reparar: confira com a estrategia quanto perde." if grave
                        else "Da para seguir, fique de olho no equilibrio.")
            quem = tel.dinamica.ultimo_toque()
            com = f" no toque com {quem}" if quem else ""
            tel.eventos.append(f"[dano] Dano novo{com}: {partes}. {conselho}")
        else:
            # guarda o maior ja visto (reparo no box zera)
            self.danos = {k: (v if v < self.danos[k] - 0.05 else max(v, self.danos[k])) for k, v in atual.items()}
        if d.mSessionState == CORRIDA:
            t = max(range(4), key=lambda k: d.mTyreWear[k])
            w = d.mTyreWear[t]
            if w < 0.1:
                self.desgaste_avisado.clear()  # pneus novos
            for limite in (0.75, 0.85):
                if w >= limite and limite not in self.desgaste_avisado:
                    self.desgaste_avisado.add(limite)
                    fim = ", perto do fim. Box em breve" if limite == 0.85 else ""
                    tel.eventos.append(f"[pneu] Pior pneu ({POS[t]}) com {w * 100:.0f}% de desgaste{fim}.")

    def _acumular(self, d):
        if self.acum is None:
            self.acum = {"n": 0, "esq": [0.0] * 4, "meio": [0.0] * 4, "dir": [0.0] * 4, "press": [0.0] * 4,
                         "freio": [0.0] * 4, "altura": [0.0] * 4, "freio_max": [0.0] * 4}
        a = self.acum
        a["n"] += 1
        for t in range(4):
            a["esq"][t] += _c(d.mTyreTempLeft[t])
            a["meio"][t] += _c(d.mTyreTempCenter[t])
            a["dir"][t] += _c(d.mTyreTempRight[t])
            a["press"][t] += d.mAirPressure[t]
            a["freio"][t] += d.mBrakeTempCelsius[t]
            a["altura"][t] += d.mRideHeight[t]
            a["freio_max"][t] = max(a["freio_max"][t], d.mBrakeTempCelsius[t])

    # ------------------------------------------------------------ fim de volta
    def _fim_de_volta(self, tel, d):
        if self.acum and self.acum["n"] > 50:
            a = self.acum
            n = a["n"]
            self.ultima_volta = {k: ([round(x / n, 4) for x in v] if k not in ("n", "freio_max") else v)
                                 for k, v in a.items()}
            self.ultima_volta["freio_max"] = [round(x) for x in a["freio_max"]]
        fuel = d.mFuelLevel * d.mFuelCapacity
        if self.fuel_inicio is not None and d.mPitMode == 0:
            g = self.fuel_inicio - fuel
            self.consumo_ult = g if 0 < g < d.mFuelCapacity * 0.5 else None
        if self.economia and self.consumo_ult and d.mSessionState == CORRIDA:
            self._economia_volta(tel, d, fuel)
        if self.metas:
            self._checar_metas(tel, d)

    # ------------------------------------------------------------ acerto
    def acerto(self, tel, d, sintoma, fase):
        v = self.ultima_volta
        dados = {}
        if v:
            pneus = {}
            for t in range(4):
                esq, meio, dir_ = v["esq"][t], v["meio"][t], v["dir"][t]
                # para pneus do lado esquerdo, o lado de dentro e o direito
                dentro, fora = (dir_, esq) if t in (0, 2) else (esq, dir_)
                bordas = (dentro + fora) / 2
                obs = []
                if dentro - fora > 12:
                    obs.append("camber negativo demais (dentro bem mais quente)")
                elif dentro - fora < 2:
                    obs.append("pouco camber (fora tao ou mais quente que dentro)")
                if meio - bordas > 4:
                    obs.append("pressao alta (meio mais quente)")
                elif bordas - meio > 4:
                    obs.append("pressao baixa (bordas mais quentes)")
                pneus[POS[t]] = {"dentro_c": round(dentro), "meio_c": round(meio), "fora_c": round(fora),
                                 "pressao": round(v["press"][t], 1), "obs": obs}
            fr = (v["freio"][0] + v["freio"][1]) / 2
            tr = (v["freio"][2] + v["freio"][3]) / 2
            media_f = sum(v["meio"][:2]) / 2
            media_t = sum(v["meio"][2:]) / 2
            dados = {
                "pneus_ultima_volta": pneus,
                "freios_media_c": {"frente": round(fr), "tras": round(tr)},
                "freios_pico_c": dict(zip(POS, v["freio_max"])),
                "altura_mm": dict(zip(POS, [round(x * 10) for x in v["altura"]])),
                "pneus_frente_vs_tras_c": round(media_f - media_t, 1),
            }
        else:
            dados = {"obs": "Ainda nao tenho uma volta completa medida; as sugestoes sao gerais."}
        dados["medido_na_pista"] = tel.dinamica.para_acerto(d)
        sug = SINTOMAS.get(sintoma, {})
        lista = sug.get(fase or "", None) or sug.get("") or sug.get("meio") or []
        return {"sintoma": sintoma, "fase": fase or "geral", "dados": dados, "sugestoes": lista,
                "obs": "Se 'o_que_os_dados_apontam' existir, prefira isso as sugestoes gerais. Sugira UMA ou DUAS mudancas por vez, pequenas (um clique). O piloto aplica no box/garagem."}

    # ------------------------------------------------------------ economia
    def modo_economia(self, tel, d, ligar, meta=None):
        if not ligar:
            self.economia = None
            return {"modo_economia": "desligado"}
        fuel = d.mFuelLevel * d.mFuelCapacity
        restantes = tel._voltas_restantes(d)
        if meta is None:
            if not restantes:
                return {"erro": "Nao sei quantas voltas faltam; diga a meta em litros por volta."}
            meta = fuel / (restantes + 0.3)
        self.economia = {"meta": meta}
        media = tel._combustivel(d).get("consumo_medio_por_volta")
        r = {"modo_economia": "ligado", "meta_litros_por_volta": round(meta, 2), "voltas_restantes": restantes}
        if media:
            r["consumo_atual"] = round(media, 2)
            r["economizar_por_volta_l"] = round(max(0.0, media - meta), 2)
            r["dica"] = _dica_economia(media, meta)
        return r

    def _economia_volta(self, tel, d, fuel):
        meta = self.economia["meta"]
        g = self.consumo_ult
        restantes = tel._voltas_restantes(d)
        if restantes:
            meta = fuel / (restantes + 0.3)  # recalcula com o que sobrou
            self.economia["meta"] = meta
        if g > meta * 1.03:
            tel.eventos.append(f"[economia] Gastou {g:.2f} litros, a meta e {meta:.2f}. {_dica_economia(g, meta)}")
        elif restantes and restantes % 3 == 0:
            tel.eventos.append(f"[economia] {g:.2f} litros na volta, dentro da meta de {meta:.2f}. Bom.")

    # ------------------------------------------------------------ metas
    def nova_meta(self, tel, d, tipo, valor, voltas):
        j = tel._jogador_idx(d)
        p = d.mParticipantInfo[j]
        voltas = max(1, int(voltas or 1))
        m = {"tipo": tipo, "valor": float(valor), "voltas": voltas, "inicio": p.mLapsCompleted,
             "feitas": 0, "ok": 0, "pos_inicio": p.mRacePosition}
        if tipo == "gap_frente":
            m["gap_inicio"] = self._gap_frente(tel, d)
        self.metas.append(m)
        return {"ok": True, "meta": _descr(m)}

    def _gap_frente(self, tel, d):
        carros = tel._carros(d)
        eu = next((c for c in carros if c.get("e_voce")), None)
        return eu.get("gap_frente_s") if eu else None

    def _checar_metas(self, tel, d):
        j = tel._jogador_idx(d)
        p = d.mParticipantInfo[j]
        fim = []
        for m in self.metas:
            m["feitas"] += 1
            t = m["tipo"]
            if t == "tempo_volta":
                if 0 < d.mLastLapTime <= m["valor"] and not d.mLapInvalidated:
                    m["ok"] += 1
                if m["ok"] >= m["voltas"]:
                    fim.append((m, True, f"{m['ok']} voltas abaixo de {_fmt(m['valor'])}"))
                elif m["feitas"] >= m["voltas"] * 2:
                    fim.append((m, False, f"so {m['ok']} de {m['voltas']} voltas abaixo de {_fmt(m['valor'])}"))
                else:
                    tel.eventos.append(f"[meta] {_fmt(d.mLastLapTime)}: {m['ok']} de {m['voltas']} voltas na meta.")
            elif t == "consumo":
                if self.consumo_ult is not None and self.consumo_ult <= m["valor"]:
                    m["ok"] += 1
                if m["feitas"] >= m["voltas"]:
                    fim.append((m, m["ok"] >= m["voltas"], f"{m['ok']} de {m['voltas']} voltas com ate {m['valor']:.2f} litros"))
            elif t == "gap_frente":
                g = self._gap_frente(tel, d)
                if g is not None and g <= m["valor"]:
                    fim.append((m, True, f"chegou a {g:.1f} s do carro da frente"))
                elif m["feitas"] >= m["voltas"]:
                    fim.append((m, False, f"gap ficou em {g:.1f} s" if g is not None else "gap nao medido"))
            elif t == "posicao":
                if p.mRacePosition <= m["valor"]:
                    fim.append((m, True, f"chegou em P{p.mRacePosition}"))
                elif m["feitas"] >= m["voltas"]:
                    fim.append((m, False, f"esta em P{p.mRacePosition}"))
        for m, ok, txt in fim:
            self.metas.remove(m)
            tel.eventos.append(f"[meta] Meta {'cumprida' if ok else 'nao cumprida'}: {txt}.")

    def listar_metas(self):
        return {"metas": [dict(_descr(m), progresso=f"{m['ok']}/{m['voltas']}", voltas_passadas=m["feitas"])
                          for m in self.metas]}


def _dica_economia(gasto, meta):
    falta = gasto - meta
    if falta <= 0:
        return "Ja esta dentro da meta."
    pct = falta / gasto
    if pct < 0.04:
        return "Tire o pe uns 50 metros antes nas duas maiores freadas."
    if pct < 0.08:
        return "Tire o pe uns 100 metros antes das freadas fortes e troque de marcha mais cedo."
    return "Precisa economizar bastante: tire o pe bem antes, troque mais cedo e use o mapa de motor mais pobre, se tiver."


def _descr(m):
    t = m["tipo"]
    if t == "tempo_volta":
        return {"meta": f"{m['voltas']} voltas abaixo de {_fmt(m['valor'])}"}
    if t == "consumo":
        return {"meta": f"{m['voltas']} voltas gastando ate {m['valor']:.2f} litros"}
    if t == "gap_frente":
        return {"meta": f"chegar a {m['valor']:.1f} s do carro da frente em {m['voltas']} voltas"}
    if t == "posicao":
        return {"meta": f"chegar em P{int(m['valor'])} em {m['voltas']} voltas"}
    return {"meta": t}
