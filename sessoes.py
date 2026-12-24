"""Sabe em que sessao o piloto esta (treino, classificacao, corrida...) e o que faz sentido em cada uma (v0.18).

- Todo resultado de ferramenta e todo aviso levam a sessao atual, para a IA nunca falar de corrida no treino.
- Avisos que nao cabem na sessao sao descartados antes de chegar na IA (filtrar).
- plano(): roteiro de saidas para o tempo que resta, com voltas, litros e o foco de cada saida.
- Na classificacao avisa a hora da ultima saida; ao trocar de sessao avisa e pede o plano novo.

Roda dentro do lock da Telemetria.
"""
import math

import ams2_shm as shm

TREINO, TESTE, QUALI, FORMACAO, CORRIDA, TIME_ATTACK = 1, 2, 3, 4, 5, 6
CORRENDO = 2

NOMES = {TREINO: "TREINO LIVRE", TESTE: "DIA DE TESTES", QUALI: "CLASSIFICACAO", FORMACAO: "VOLTA DE APRESENTACAO",
         CORRIDA: "CORRIDA", TIME_ATTACK: "TIME TRIAL"}

FOCO = {
    TREINO: "Preparar o carro: volta de referencia, acerto, consumo, ritmo longo e simulacao de classificacao. Posicao, "
            "gaps, ultrapassagem, perda no box e estrategia NAO importam aqui: nao fale deles. Voltar para a garagem "
            "nao custa nada. Com dano, o certo e voltar para a garagem, consertar e sair de novo.",
    QUALI: "Uma volta rapida: pouco combustivel, pneu novo na temperatura, pista livre e a hora certa de sair. O que vale "
           "e o tempo de volta e a distancia para a pole. NAO fale de estrategia de corrida, undercut, ritmo longo, "
           "economia de combustivel nem perda no box.",
    CORRIDA: "Resultado: posicao, gaps, stints, combustivel ate o fim, desgaste, paradas, rivais e bandeiras. NAO proponha "
             "testar acerto nem voltas de referencia: na corrida so muda o que da para mudar no box ou no volante.",
}
FOCO[TESTE] = FOCO[TREINO]
FOCO[FORMACAO] = "Volta de apresentacao: aquecer pneus e freios, manter a posicao e preparar a largada. Uma frase so."
FOCO[TIME_ATTACK] = "Volta rapida sozinho na pista: tracado, freadas e acerto para uma volta. Nao existe rival, box nem corrida."

# rotulos de aviso que so fazem sentido em algumas sessoes; o que nao esta aqui passa em todas
_SO_EM = {
    "[setor]": {CORRIDA}, "[economia]": {CORRIDA}, "[largada]": {CORRIDA}, "[briefing]": {CORRIDA},
    "[entrevista]": {CORRIDA}, "[punicao]": {CORRIDA, QUALI}, "[quali]": {QUALI},
    "[treino]": {TREINO, TESTE}, "[coach]": {TREINO, TESTE, QUALI, TIME_ATTACK},
}
# avisos sem rotulo que so existem em corrida
_TEXTOS_CORRIDA = ("entrou no box", "saiu do box", "abandonou", "Ganhou posicao", "Perdeu posicao", "Janela de box",
                   "tirando", "Ultima volta", "Faltam 5 voltas", "Volta mais rapida da corrida")


def nome(d):
    return NOMES.get(d.mSessionState, "FORA DE SESSAO")


def de_treino(d):
    return d.mSessionState in (TREINO, TESTE)


def e_corrida(d):
    return d.mSessionState in (CORRIDA, FORMACAO)


def cabe(texto, sessao):
    """Esse aviso faz sentido nessa sessao?"""
    for rotulo, onde in _SO_EM.items():
        if texto.startswith(rotulo):
            return sessao in onde
    if sessao not in (CORRIDA, FORMACAO) and any(t in texto for t in _TEXTOS_CORRIDA):
        return False
    return True


def contexto(d):
    """Frase curta com a sessao atual, para a IA."""
    s = d.mSessionState
    return f"SESSAO ATUAL: {nome(d)}. {FOCO.get(s, 'O piloto esta nos menus ou fora da pista.')}"


def conselho_de_dano(d, grave):
    s = d.mSessionState
    if s == CORRIDA:
        return ("Vale considerar parar para reparar: confira com a estrategia quanto perde." if grave
                else "Da para seguir, fique de olho no equilibrio.")
    if s in (TREINO, TESTE):
        return ("Diga para voltar para a garagem e consertar; no treino isso nao custa nada. Os tempos com dano nao "
                "servem para avaliar o acerto. Nao fale de estrategia." if grave else
                "Dano leve. Os tempos dessa volta nao servem para avaliar o acerto.")
    if s == QUALI:
        return ("Essa volta acabou: volte para o box, conserte e veja se ainda da tempo de outra tentativa." if grave
                else "Dano leve: termine a volta se ela estiver boa.")
    return "Fique de olho no equilibrio."


class Sessoes:
    def __init__(self):
        self.atual = self.cand = None
        self.desde = 0.0
        self.limpar()

    def limpar(self):
        self.avisados = set()

    # ------------------------------------------------------------ por tick
    def atualizar(self, tel, d, agora):
        s = d.mSessionState
        if s != self.cand:
            self.cand, self.desde = s, agora
        # ao sair da sessao o jogo passa por estados soltos: so vale o que fica 5 s, e fora de sessao nao apaga a ultima
        if s != self.atual and s and agora - self.desde >= 5:
            antes, self.atual = self.atual, s
            self.avisados.clear()
            if s in FOCO and s not in (FORMACAO, CORRIDA):
                # na corrida quem abre e o [briefing] no grid
                veio = f" (antes era {NOMES[antes]})" if antes in NOMES else ""
                tel.eventos.append(f"[sessao] Agora e {NOMES[s]}{veio}. Chame plano_da_sessao e proponha o plano em no "
                                   "maximo duas frases: o que fazer na primeira saida e com quantos litros.")
        if s == QUALI:
            self._hora_de_sair(tel, d)

    def _hora_de_sair(self, tel, d):
        """Parado no box na classificacao: avisa quando ainda da tempo de so mais uma saida."""
        if d.mPitMode not in (2, 4) or "ultima_saida" in self.avisados:
            return
        resta, volta = tel.tempo_restante_s(d), self._volta_s(tel, d)
        if not resta or not volta:
            return
        precisa = volta * 2.25 + 20  # volta de saida mais lenta, abrir a volta antes do fim, e folga
        if resta <= precisa + 75:
            self.avisados.add("ultima_saida")
            if resta >= volta * 1.25:
                tel.eventos.append(f"[quali] Faltam {resta / 60:.1f} minutos: e a hora da ultima saida para abrir volta.")

    # ------------------------------------------------------------ medidas
    @staticmethod
    def _volta_s(tel, d):
        """Tempo de volta de referencia: do piloto, da memoria dele ou do mais rapido da sessao."""
        if d.mBestLapTime > 0:
            return d.mBestLapTime
        r = (tel.memoria.dados.get(tel.memoria.chave) or {}).get("recorde_s") if tel.memoria.chave else None
        if r:
            return r
        t = [x for x in d.mFastestLapTimes[:max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))] if x > 0]
        return min(t) if t else None

    @staticmethod
    def _consumo(tel):
        if tel._consumos:
            u = tel._consumos[-5:]
            return sum(u) / len(u), "medido nesta sessao"
        c = (tel.memoria.dados.get(tel.memoria.chave) or {}).get("consumo_medio_l") if tel.memoria.chave else None
        return (c, "da memoria deste carro e pista") if c else (None, None)

    # ------------------------------------------------------------ plano
    def plano(self, tel, d):
        """Ferramenta plano_da_sessao."""
        s = d.mSessionState
        volta, (consumo, origem) = self._volta_s(tel, d), self._consumo(tel)
        resta = tel.tempo_restante_s(d)
        r = {"sessao": nome(d), "foco": FOCO.get(s, "fora de sessao"),
             "tempo_restante_min": round(resta / 60, 1) if resta else None,
             "combustivel_agora_l": round(d.mFuelLevel * d.mFuelCapacity, 1), "tanque_l": round(d.mFuelCapacity),
             "consumo_por_volta_l": round(consumo, 2) if consumo else None}
        if origem:
            r["consumo_origem"] = origem
        if d.mRainDensity > 0.05:
            r["clima"] = "chovendo: os dados desta sessao so valem para pista molhada"

        def litros(voltas):
            return min(math.ceil((voltas + 0.5) * consumo), round(d.mFuelCapacity)) if consumo else None
        if s in (TREINO, TESTE):
            r["saidas"] = self._saidas_treino(d, resta, volta, litros)
        elif s == QUALI:
            r["saidas"] = self._saidas_quali(resta, volta, litros)
        elif e_corrida(d):
            r["stints"] = self._stints(tel, d, consumo)
        elif s == TIME_ATTACK:
            r["saidas"] = [{"o_que": "voltas rapidas seguidas; compare com a melhor pelo coach"}]
        if s != CORRIDA and not consumo:
            r["obs"] = "Ainda nao sei o consumo: a primeira saida serve tambem para medir."
        return r

    @staticmethod
    def _saidas_treino(d, resta, volta, litros):
        def saida(o_que, voltas, foco):
            x = {"o_que": o_que, "voltas": voltas, "foco": foco}
            if litros(voltas):
                x["litros"] = litros(voltas)
            return x
        # (saida, minutos parado depois, ordem de importancia: 1 fica por ultimo quando falta tempo)
        lista = [
            (saida("referencia", 4, "carro no acerto atual, 1 volta para aquecer e 3 limpas; conta o que sentiu em entrada, "
                   "meio e saida, em curva lenta e rapida"), 1),
            (saida("bloco de acerto 1", 4, "mudancas do acerto pelo relato, mesmo pneu e mesmos litros da referencia para "
                   "comparar certo"), 1),
            (saida("bloco de acerto 2", 4, "ajuste fino do que ficou faltando, ou volta ao anterior se piorou"), 3),
            (saida("ritmo longo", 10, "litros de corrida, ritmo constante: mede consumo, desgaste e se o carro muda com o "
                   "tanque cheio"), 2),
            (saida("simulacao de classificacao", 3, "pouco combustivel e pneu novo: 1 volta de aquecimento, 1 rapida, 1 para "
                   "voltar"), 2),
        ]
        if resta and volta:
            tempo = [(x["voltas"] * volta + 120, imp) for x, imp in lista]
            cabem, soma = set(), 0.0
            for k in sorted(range(len(lista)), key=lambda k: (lista[k][1], k)):
                if soma + tempo[k][0] <= resta:
                    cabem.add(k)
                    soma += tempo[k][0]
            escolhidas = [dict(lista[k][0]) for k in sorted(cabem)]
            if not escolhidas:
                n = max(1, int((resta - 60) / volta))
                escolhidas = [dict(lista[0][0], voltas=n, foco="o que der de voltas limpas no tempo que resta")]
                if litros(n):
                    escolhidas[0]["litros"] = litros(n)
            for x in escolhidas:
                x["minutos"] = round((x["voltas"] * volta + 120) / 60)
            return escolhidas
        return [dict(x) for x, _ in lista]

    @staticmethod
    def _saidas_quali(resta, volta, litros):
        base = {"o_que": "tentativa", "voltas": 3, "foco": "1 volta para aquecer pneu e freio, 1 rapida, 1 para voltar"}
        if litros(3):
            base["litros"] = litros(3)
        if not resta or not volta:
            return [base]
        n = max(0, int((resta + volta * 0.75) // (volta * 3.2 + 90)))  # a volta de volta ao box pode passar do fim
        if n == 0:
            if resta > volta * 1.3:
                return [dict(base, foco="unica tentativa: saia agora, aqueca forte e abra a volta antes do tempo acabar")]
            return [{"o_que": "sem tempo para outra volta", "voltas": 0}]
        n = min(n, 3)
        saidas = [dict(base, o_que=f"tentativa {k + 1}") for k in range(n)]
        saidas[0]["foco"] += "; garante um tempo seguro"
        if n > 1:
            saidas[-1]["foco"] += "; a ultima costuma ser a mais rapida, com a pista mais emborrachada"
            saidas[-1]["sair_com_restando_min"] = round((volta * 2.25 + 60) / 60, 1)
        return saidas

    @staticmethod
    def _stints(tel, d, consumo):
        restantes = tel._voltas_restantes(d)
        if not restantes or not consumo:
            return {"obs": "Ainda nao da para dividir em stints: faltam o consumo medio ou o numero de voltas."}
        agora = d.mFuelLevel * d.mFuelCapacity
        total = (restantes + 0.5) * consumo
        max_stint = max(1, int(d.mFuelCapacity / consumo - 0.5))
        paradas = 0 if total <= agora else math.ceil((total - agora) / d.mFuelCapacity)
        r = {"voltas_restantes": restantes, "paradas_por_combustivel": paradas, "stint_maximo_no_tanque": max_stint}
        w = max(d.mTyreWear)
        feitas = d.mParticipantInfo[tel._jogador_idx(d)].mLapsCompleted - tel.hist.stint_inicio
        if w > 0.05 and feitas >= 2:
            fim = int((0.8 - w) / (w / feitas))
            r["pneu_aguenta_mais_voltas"] = max(0, fim)
            if fim < restantes and paradas == 0:
                paradas = r["paradas_por_pneu"] = math.ceil((restantes - fim) / max(1, 0.8 / (w / feitas)))
        n = paradas + 1
        base, extra = divmod(restantes, n)
        r["divisao_sugerida"] = [base + (1 if k < extra else 0) for k in range(n)]
        r["obs"] = "Para a volta exata de parar e o trafego, use a ferramenta estrategia."
        return r
