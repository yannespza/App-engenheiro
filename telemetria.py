"""Transforma a memoria do AMS2 em informacao de corrida: classificacao, gaps,
combustivel, pneus. Roda em segundo plano e guarda o historico necessario."""
import threading
import time

import acerto_carro
import ams2_shm as shm
import campos
import coach
import corrida
import dinamica
import memoria
import relatorio
import saude
import sessoes
import setores

N_PONTOS_GAP = 100  # marcas por volta usadas para medir gaps entre carros


def _fmt_tempo(seg):
    if seg is None or seg <= 0:
        return None
    m, s = divmod(seg, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


def _tempo_restante_s(d):
    """mEventTimeRemaining: o header diz milissegundos, mas ha versoes que mandam segundos.
    Usa a duracao da sessao (minutos) para decidir."""
    v = d.mEventTimeRemaining
    if v is None or v <= 0:
        return None
    dur = d.mSessionDuration * 60 if d.mSessionDuration > 0 else None
    if dur:
        return v / 1000.0 if v > dur * 1.5 else v
    return v / 1000.0 if v > 36000 else v


def _bar(p):
    """O AMS2 manda a pressao em kPa (158 = 1,58 bar), embora o arquivo oficial diga PSI."""
    return round(p / 100 if p > 60 else p * 0.0689476, 2)


class Telemetria:
    def __init__(self, intervalo=0.05):
        self.leitor = shm.AMS2Reader()
        self.intervalo = intervalo
        self.lock = threading.Lock()
        self.dados = None
        self.erro = None
        # gap: nome -> {marca_total: instante}
        self._marcas = {}
        # combustivel
        self._volta_jogador = None
        self._fuel_inicio_volta = None
        self._consumos = []
        self._tempos_volta = []
        self._sessao = None
        self.eventos = []  # avisos para o engenheiro falar sozinho
        self._avisos_feitos = set()
        self.hist = corrida.Historico()
        self.coach = coach.Coach()
        self.saude = saude.Saude()
        self.memoria = memoria.Memoria()
        self.relatorio = relatorio.Relatorio()
        self.setores = setores.Setores()
        self.dinamica = dinamica.Dinamica()
        self.campos = campos.Campos()
        self.acertos = acerto_carro.Acertos()
        self.sessoes = sessoes.Sessoes()
        self.radio_ativo = True
        self.perda_box_padrao = None
        self._thread = None
        self._parar = threading.Event()

    # ---------- ciclo ----------
    def iniciar(self):
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()

    def parar(self):
        self._parar.set()

    def _loop(self):
        while not self._parar.is_set():
            try:
                d = self.leitor.ler()
                if d.mGameState == 0:  # GAME_EXITED: jogo fechado ou memoria zerada
                    raise RuntimeError("O AMS2 nao esta mandando dados. Abra o jogo e entre na pista.")
                with self.lock:
                    self._atualizar(d)
                    self.dados = d
                    self.erro = None
            except Exception as e:  # jogo fechado, memoria desligada etc.
                with self.lock:
                    self.erro = str(e)
                    self.dados = None
                self.leitor.fechar()
                time.sleep(2)
            time.sleep(self.intervalo)

    # ---------- historico ----------
    def _jogador_idx(self, d):
        i = d.mViewedParticipantIndex
        return i if 0 <= i < shm.STORED_PARTICIPANTS_MAX else 0

    def _atualizar(self, d):
        agora = time.monotonic()
        sessao = (d.mSessionState, shm.texto(d.mTrackLocation), shm.texto(d.mCarName))
        if sessao != self._sessao:
            self._sessao = sessao
            self._marcas.clear()
            self._consumos.clear()
            self._tempos_volta.clear()
            self._volta_jogador = None
            self._avisos_feitos.clear()
            self.hist.limpar()
            self.coach.limpar()
            self.saude.limpar()
            self.memoria.limpar()
            self.relatorio.limpar()
            self.setores.limpar()
            self.dinamica.limpar()
            self.acertos.limpar()

        pista = d.mTrackLength or 0
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        if pista > 0:
            for i in range(n):
                p = d.mParticipantInfo[i]
                if not p.mIsActive:
                    continue
                nome = shm.texto(p.mName)
                total = (p.mLapsCompleted + max(0.0, p.mCurrentLapDistance) / pista) * N_PONTOS_GAP
                marcas = self._marcas.setdefault(nome, {})
                k = int(total)
                if k not in marcas:
                    marcas[k] = agora
                    # guarda so as ultimas ~3 voltas
                    if len(marcas) > 3 * N_PONTOS_GAP:
                        for velho in sorted(marcas)[: len(marcas) - 3 * N_PONTOS_GAP]:
                            del marcas[velho]

        n_ev = len(self.eventos)
        self.sessoes.atualizar(self, d, agora)
        n_livre = len(self.eventos)  # o aviso de troca de sessao sai mesmo com o radio quieto
        self.hist.atualizar(self, d, agora)
        try:
            self.coach.atualizar(self, d)
        except Exception as e:  # o coach nunca pode derrubar a telemetria
            print("coach:", e)
        for nome in ("dinamica", "setores", "campos", "acertos"):  # dinamica antes da saude: o aviso de dano diz com quem foi
            try:
                getattr(self, nome).atualizar(self, d, agora)
            except Exception as e:
                print(f"{nome}:", e)
        try:
            self.saude.atualizar(self, d, agora)
        except Exception as e:
            print("saude:", e)
        try:
            self.memoria.atualizar(self, d, agora)
        except Exception as e:
            print("memoria:", e)
        try:
            self.relatorio.atualizar(self, d)
        except Exception as e:
            print("relatorio:", e)
        if not self.radio_ativo:
            del self.eventos[n_livre:]  # radio espontaneo desligado: so guarda o historico
        self.eventos[n_ev:] = [e for e in self.eventos[n_ev:] if sessoes.cabe(e, d.mSessionState)]

        # combustivel e tempo por volta do jogador
        j = self._jogador_idx(d)
        volta = d.mParticipantInfo[j].mLapsCompleted
        fuel_l = d.mFuelLevel * d.mFuelCapacity
        if self._volta_jogador is None:
            self._volta_jogador = volta
            self._fuel_inicio_volta = fuel_l
        elif volta != self._volta_jogador:
            if volta == self._volta_jogador + 1 and d.mPitMode == 0:
                gasto = self._fuel_inicio_volta - fuel_l
                if 0 < gasto < d.mFuelCapacity * 0.5:
                    self._consumos.append(gasto)
                if d.mLastLapTime > 0:
                    self._tempos_volta.append(d.mLastLapTime)
            self._volta_jogador = volta
            self._fuel_inicio_volta = fuel_l
            self._checar_avisos(d)

    def _checar_avisos(self, d):
        """Gera avisos uma vez por volta."""
        c = self._combustivel(d)
        voltas_fuel = c.get("voltas_de_combustivel")
        if voltas_fuel is not None and voltas_fuel < 3 and d.mSessionState == 5:
            chave = ("fuel", int(voltas_fuel))
            if chave not in self._avisos_feitos and c.get("falta_para_o_fim_litros", 1) > 0:
                self._avisos_feitos.add(chave)
                self.eventos.append(
                    f"Combustivel para so {voltas_fuel:.1f} voltas. Falta {c.get('voltas_restantes')} voltas.")
        desg = max(d.mTyreWear)
        if desg > 0.6 and ("pneu", 60) not in self._avisos_feitos:
            self._avisos_feitos.add(("pneu", 60))
            self.eventos.append(f"Desgaste de pneu passou de 60% (pior pneu em {desg*100:.0f}%).")

    # ---------- consultas (usadas como ferramentas pela IA) ----------
    def _gap_entre(self, atras, frente):
        """Segundos que o carro 'atras' esta do carro 'frente', pelas marcas de pista."""
        ma, mf = self._marcas.get(atras), self._marcas.get(frente)
        if not ma or not mf:
            return None
        k = max(ma)
        if k in mf:
            return round(ma[k] - mf[k], 2)
        return None

    def _carros(self, d):
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        j = self._jogador_idx(d)
        carros = []
        for i in range(n):
            p = d.mParticipantInfo[i]
            if not p.mIsActive:
                continue
            carros.append({
                "idx": i,
                "posicao": p.mRacePosition,
                "piloto": shm.texto(p.mName),
                "carro": shm.texto(d.mCarNames[i]),
                "classe": shm.texto(d.mCarClassNames[i]),
                "voltas_completas": p.mLapsCompleted,
                "ultima_volta": _fmt_tempo(d.mLastLapTimes[i]),
                "melhor_volta": _fmt_tempo(d.mFastestLapTimes[i]),
                "no_box": shm.nome_enum(shm.PIT_MODES, d.mPitModes[i]),
                "estado": shm.nome_enum(shm.RACE_STATES, d.mRaceStates[i]),
                "e_voce": i == j,
            })
        carros.sort(key=lambda c: c["posicao"] or 999)
        # gap para o lider e para o carro da frente
        for k, c in enumerate(carros):
            if k == 0:
                c["gap_lider_s"] = 0.0
                continue
            lider, frente = carros[0], carros[k - 1]
            vl = lider["voltas_completas"] - c["voltas_completas"]
            c["gap_lider_s"] = self._gap_entre(c["piloto"], lider["piloto"])
            c["gap_frente_s"] = self._gap_entre(c["piloto"], frente["piloto"])
            if vl >= 2:
                c["voltas_atras_do_lider"] = vl
        return carros

    def _combustivel(self, d):
        fuel_l = d.mFuelLevel * d.mFuelCapacity
        r = {"combustivel_litros": round(fuel_l, 2), "tanque_litros": round(d.mFuelCapacity, 1)}
        if self._consumos:
            ult = self._consumos[-5:]
            media = sum(ult) / len(ult)
            r["consumo_medio_por_volta"] = round(media, 2)
            r["voltas_de_combustivel"] = round(fuel_l / media, 1) if media > 0 else None
        if self._tempos_volta:
            ult = self._tempos_volta[-5:]
            r["tempo_medio_volta"] = _fmt_tempo(sum(ult) / len(ult))
        restantes = self._voltas_restantes(d)
        if restantes is not None:
            r["voltas_restantes"] = restantes
            if "consumo_medio_por_volta" in r:
                precisa = restantes * r["consumo_medio_por_volta"] + 0.5 * r["consumo_medio_por_volta"]
                r["falta_para_o_fim_litros"] = round(max(0.0, precisa - fuel_l), 1)
        return r

    def _voltas_restantes(self, d):
        j = self._jogador_idx(d)
        feitas = d.mParticipantInfo[j].mLapsCompleted
        if d.mLapsInEvent > 0:
            return max(0, d.mLapsInEvent - feitas)
        restante = _tempo_restante_s(d)
        if restante and self._tempos_volta:
            ult = self._tempos_volta[-5:]
            media = sum(ult) / len(ult)
            return int(restante / media) + 1
        return None

    def _sem_dados(self):
        return {"erro": self.erro or "Sem dados do jogo ainda. O AMS2 esta aberto e na pista?"}

    def resumo(self):
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            j = self._jogador_idx(d)
            p = d.mParticipantInfo[j]
            r = {
                "pista": shm.texto(d.mTranslatedTrackLocation) or shm.texto(d.mTrackLocation),
                "variante": shm.texto(d.mTranslatedTrackVariation) or shm.texto(d.mTrackVariation),
                "sessao": shm.nome_enum(shm.SESSION_STATES, d.mSessionState),
                "estado_jogo": shm.nome_enum(shm.GAME_STATES, d.mGameState),
                "carro": shm.texto(d.mCarName),
                "classe": shm.texto(d.mCarClassName),
                "posicao": p.mRacePosition,
                "participantes": d.mNumParticipants,
                "volta_atual": p.mCurrentLap,
                "voltas_no_evento": d.mLapsInEvent or None,
                "tempo_restante": _fmt_tempo(_tempo_restante_s(d)),
                "ultima_volta": _fmt_tempo(d.mLastLapTime),
                "melhor_volta": _fmt_tempo(d.mBestLapTime),
                "volta_atual_tempo": _fmt_tempo(d.mCurrentTime),
                "volta_invalidada": bool(d.mLapInvalidated),
                "gap_carro_da_frente_s": round(d.mSplitTimeAhead, 2) if d.mSplitTimeAhead > 0 else None,
                "gap_carro_de_tras_s": round(d.mSplitTimeBehind, 2) if d.mSplitTimeBehind > 0 else None,
                "bandeira": shm.nome_enum(shm.FLAG_COLOURS, d.mHighestFlagColour),
                "box": shm.nome_enum(shm.PIT_MODES, d.mPitMode),
                "box_agendado": shm.nome_enum(shm.PIT_SCHEDULES, d.mPitSchedule),
                "parada_obrigatoria_ate_volta": d.mEnforcedPitStopLap if d.mEnforcedPitStopLap > 0 else None,
                "chuva": round(d.mRainDensity, 2),
                "temp_pista_c": dinamica.temp_pista(d),
                "temp_ar_c": round(d.mAmbientTemperature, 1),
            }
            r.update(self._combustivel(d))
            return r

    def classificacao(self, maximo=30):
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            return {"classificacao": self._carros(d)[:maximo]}

    def adversario(self, referencia="frente", posicao=None):
        """referencia: 'frente', 'tras', 'lider' ou 'posicao' (com posicao=N)."""
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            carros = self._carros(d)
            eu = next((c for c in carros if c["e_voce"]), None)
            if eu is None:
                return {"erro": "Nao achei o seu carro na lista."}
            k = carros.index(eu)
            if referencia == "frente":
                alvo = carros[k - 1] if k > 0 else None
            elif referencia == "tras":
                alvo = carros[k + 1] if k + 1 < len(carros) else None
            elif referencia == "lider":
                alvo = carros[0]
            else:
                alvo = next((c for c in carros if c["posicao"] == posicao), None)
            if alvo is None:
                return {"erro": "Nao ha carro nessa posicao."}
            r = dict(alvo)
            if alvo is not eu:
                if alvo["posicao"] < eu["posicao"]:
                    r["voce_esta_atras_dele_s"] = self._gap_entre(eu["piloto"], alvo["piloto"])
                else:
                    r["ele_esta_atras_de_voce_s"] = self._gap_entre(alvo["piloto"], eu["piloto"])
            return r

    def carro(self):
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            pneus = {}
            for t in range(shm.TYRE_MAX):
                pneus[shm.TYRES[t]] = {
                    "desgaste_pct": round(d.mTyreWear[t] * 100, 1),
                    "temp_banda_c": round(d.mTyreTreadTemp[t] - 273.15, 1) if d.mTyreTreadTemp[t] > 100 else round(d.mTyreTemp[t], 1),
                    "pressao_bar": _bar(d.mAirPressure[t]),
                    "temp_freio_c": round(d.mBrakeTempCelsius[t], 0),
                    "dano_freio_pct": round(d.mBrakeDamage[t] * 100, 1),
                    "dano_suspensao_pct": round(d.mSuspensionDamage[t] * 100, 1),
                }
            return {
                "composto": shm.texto(d.mTyreCompound[0]),
                "pneus": pneus,
                "dano_aero_pct": round(d.mAeroDamage * 100, 1),
                "dano_motor_pct": round(d.mEngineDamage * 100, 1),
                "temp_agua_c": round(d.mWaterTempCelsius, 1),
                "temp_oleo_c": round(d.mOilTempCelsius, 1),
                "ajustes": self.dinamica.ajustes(d),
                **self._combustivel(d),
            }

    def volta_atual(self):
        """(volta em andamento, voltas completas) do jogador, ou (None, None)."""
        with self.lock:
            d = self.dados
            if d is None:
                return None, None
            p = d.mParticipantInfo[self._jogador_idx(d)]
            return p.mCurrentLap, p.mLapsCompleted

    def plano_parada(self, volta_da_parada=None, margem_voltas=0.5):
        """Conta de combustivel para chegar ao fim, com ou sem parada.

        volta_da_parada: numero da volta (como o jogo mostra) em cujo final voce entra no box.
        """
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            return self._plano_sem_lock(d, volta_da_parada, margem_voltas)

    def _plano_sem_lock(self, d, volta_da_parada=None, margem_voltas=0.5):
        if True:
            if not self._consumos:
                return {"erro": "Ainda nao tenho consumo medio: preciso de pelo menos uma volta completa sem box."}
            ult = self._consumos[-5:]
            media = sum(ult) / len(ult)
            p = d.mParticipantInfo[self._jogador_idx(d)]
            pista = d.mTrackLength or 0
            frac = (max(0.0, p.mCurrentLapDistance) / pista) if pista > 0 else 0.0
            percorrido = p.mLapsCompleted + min(frac, 0.999)
            fuel = d.mFuelLevel * d.mFuelCapacity
            restantes = self._voltas_restantes(d)
            if restantes is None:
                return {"erro": "Nao sei quantas voltas faltam (corrida por tempo sem volta medida ainda)."}
            total = p.mLapsCompleted + restantes  # voltas que voce vai completar ao todo
            ate_o_fim = max(0.0, total - percorrido)
            precisa_total = (ate_o_fim + margem_voltas) * media
            r = {
                "volta_atual": p.mCurrentLap,
                "voltas_ate_o_fim": round(ate_o_fim, 1),
                "consumo_medio_por_volta": round(media, 2),
                "combustivel_agora_litros": round(fuel, 1),
                "precisa_ate_o_fim_litros": round(precisa_total, 1),
                "falta_para_o_fim_litros": round(max(0.0, precisa_total - fuel), 1),
                "da_pra_terminar_sem_parar": fuel >= precisa_total,
                "ultima_volta_possivel_sem_parar": p.mLapsCompleted + int((fuel - margem_voltas * media) / media) if media > 0 else None,
                "margem_voltas": margem_voltas,
            }
            if volta_da_parada is not None:
                voltas_ate_box = max(0.0, volta_da_parada - percorrido)
                chega_com = fuel - voltas_ate_box * media
                depois = max(0.0, total - volta_da_parada)
                precisa_depois = (depois + margem_voltas) * media
                cabe = max(0.0, d.mFuelCapacity - max(0.0, chega_com))
                colocar = min(max(0.0, precisa_depois - max(0.0, chega_com)), cabe)
                r.update({
                    "volta_da_parada": volta_da_parada,
                    "chega_no_box_com_litros": round(chega_com, 1),
                    "nao_chega_no_box": chega_com < 0,
                    "voltas_depois_da_parada": round(depois, 1),
                    "litros_a_colocar": int(round(colocar + 0.49)),
                    "tanque_nao_comporta": precisa_depois - max(0.0, chega_com) > cabe,
                })
            return r

    def estrategia(self):
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            if not sessoes.e_corrida(d):
                return {"erro": f"Nao existe estrategia de corrida agora: a sessao e {sessoes.nome(d)}.",
                        "plano_da_sessao": self.sessoes.plano(self, d)}
            return corrida.estrategia(self, d, self.hist, self.perda_box_padrao)

    def analise_volta(self):
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            return self.coach.consulta(self, d)

    def _com_dados(self, f, *a):
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            return f(self, d, *a)

    def acerto(self, relato="", problemas=None):
        return self._com_dados(lambda _t, d: self.acertos.pacote(self, d, relato, problemas))

    @staticmethod
    def tempo_restante_s(d):
        return _tempo_restante_s(d)

    def plano_da_sessao(self):
        return self._com_dados(self.sessoes.plano)

    def contexto(self):
        """Sessao atual em uma frase, ou None sem dados do jogo."""
        with self.lock:
            return sessoes.contexto(self.dados) if self.dados is not None else None

    def acerto_atual(self):
        return self._com_dados(self.acertos.atual)

    def anotar_acerto(self, acao, args):
        return self._com_dados(self.acertos.mudanca, acao, args)

    def modo_economia(self, ligar, meta=None):
        def f(_t, d):
            if ligar and not sessoes.e_corrida(d):
                return {"erro": f"Modo economia so faz sentido na corrida. A sessao e {sessoes.nome(d)}."}
            return self.saude.modo_economia(self, d, ligar, meta)
        return self._com_dados(f)

    def nova_meta(self, tipo, valor, voltas):
        return self._com_dados(self.saude.nova_meta, tipo, valor, voltas)

    def briefing(self):
        return self._com_dados(self.memoria.briefing)

    def memoria_piloto(self):
        return self._com_dados(self.memoria.consulta)

    def comparar_setores(self, referencia="frente", posicao=None):
        return self._com_dados(self.setores.consulta, referencia, posicao)

    def bandeiras_e_punicoes(self):
        return self._com_dados(self.setores.situacao)

    def pilotagem(self):
        return self._com_dados(lambda _t, d: self.dinamica.consulta(d))

    def clima(self):
        return self._com_dados(lambda _t, d: self.dinamica.clima(d))

    def relatorio_corrida(self):
        return self._com_dados(self.relatorio.consulta)

    def metas(self):
        with self.lock:
            return self.saude.listar_metas()

    def treino_guiado(self, acao):
        with self.lock:
            d = self.dados
            if d is None:
                return self._sem_dados()
            return self.coach.treino_guiado(self, d, acao)

    def painel(self):
        """Numeros para a janela (atualizada 1x por segundo)."""
        with self.lock:
            d = self.dados
            if d is None:
                return None
            j = self._jogador_idx(d)
            p = d.mParticipantInfo[j]
            carros = self._carros(d)
            eu = next((c for c in carros if c["e_voce"]), None)
            k = carros.index(eu) if eu else None
            frente = tras = c_f = c_t = None
            if eu is not None:
                if k > 0:
                    f = c_f = carros[k - 1]
                    frente = {"nome": f["piloto"], "pos": f["posicao"],
                              "gap": self._gap_entre(eu["piloto"], f["piloto"])}
                if k + 1 < len(carros):
                    t = c_t = carros[k + 1]
                    tras = {"nome": t["piloto"], "pos": t["posicao"],
                            "gap": self._gap_entre(t["piloto"], eu["piloto"])}
            for r, rival in ((frente, c_f), (tras, c_t)):
                if r:
                    r["setores"] = self.setores.delta(eu["piloto"], r["nome"])[0]
                    r["punicao"] = setores.PUNICOES.get(d.mPitSchedules[rival["idx"]])
            c = self._combustivel(d)
            temps = []
            for t in range(shm.TYRE_MAX):
                tt = d.mTyreTreadTemp[t]
                temps.append(round(tt - 273.15) if tt > 100 else round(d.mTyreTemp[t]))
            return {
                "pista": shm.texto(d.mTranslatedTrackLocation) or shm.texto(d.mTrackLocation),
                "carro": shm.texto(d.mCarName),
                "sessao": shm.nome_enum(shm.SESSION_STATES, d.mSessionState),
                "pos": p.mRacePosition, "total": d.mNumParticipants,
                "volta": p.mCurrentLap, "voltas": d.mLapsInEvent or None,
                "tempo_restante": _fmt_tempo(_tempo_restante_s(d)),
                "ultima": _fmt_tempo(d.mLastLapTime), "melhor": _fmt_tempo(d.mBestLapTime),
                "fuel_l": c.get("combustivel_litros"), "fuel_voltas": c.get("voltas_de_combustivel"),
                "fuel_pct": d.mFuelLevel, "falta_l": c.get("falta_para_o_fim_litros"),
                "frente": frente, "tras": tras,
                "desgaste": [round(x * 100) for x in d.mTyreWear], "temp_pneus": temps,
                "bandeira": shm.nome_enum(shm.FLAG_COLOURS, d.mHighestFlagColour),
                "box": shm.nome_enum(shm.PIT_MODES, d.mPitMode),
                "box_pedido": d.mPitSchedule in shm.BOX_PEDIDO,
                "punicao": setores.PUNICOES.get(d.mPitSchedule),
                "chuva": d.mRainDensity,
            }

    def momento_de_falar(self):
        """Silencio inteligente: True na reta, parado ou no box; False em curva/freada."""
        with self.lock:
            d = self.dados
            if d is None or d.mGameState != 2:
                return True
            if d.mSpeed < 8 or d.mPitMode != 0:
                return True
            reta = abs(d.mSteering) < 0.12 and abs(d.mAngularVelocity[1]) < 0.15
            return reta and d.mBrake < 0.05 and d.mThrottle > 0.6

    def pegar_eventos(self):
        with self.lock:
            ev, self.eventos = self.eventos, []
            return ev
