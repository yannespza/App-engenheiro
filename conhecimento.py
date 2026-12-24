"""Base de conhecimento de acerto de monopostos e o calculo do pacote de mudancas (v0.18).

EFEITOS diz o que acontece com o carro ao SUBIR cada ajuste uma dose. O piloto conta os problemas (sintoma, fase,
velocidade, intensidade), cada problema vira um alvo nessas mesmas dimensoes, e montar_pacote() escolhe as mudancas que
juntas mais se aproximam do alvo com menos efeito colateral, uma por grupo de ajuste.

Dimensoes de equilibrio (positivo = o carro gira mais; negativo = sai mais de frente):
  entrada, meio_lento, meio_rapido, saida
Outras (positivo = mais):
  empurra (frente aberta ao acelerar), solta (traseira escapa de uma vez ao acelerar), tracao, freada (estabilidade),
  reta (velocidade final), absorve (zebra e ondulacao), resposta, folga_f e folga_t (distancia do chao), trava_f, trava_t

Fontes (consultadas em dezembro de 2026):
  - automobilista2.wiki.gg, Setup Guide, e a explicacao de cada ajuste na propria tela do jogo
  - Steam, guia 3511705326 (acerto no AMS2, Apex Bandit)
  - forum.reizastudios.com: 12230 (diferencial), 23591 (pressao dos pneus), 25338 (sair de frente e de traseira)
  - f1technical.net 10696 (amortecedores em curva), formula1-dictionary.net/set_up_wet.html (chuva)
  - manual da Super Formula Lights no iRacing (3a mola, altura e rake em monoposto com asa)
  - simracingmanual.com/setups/springs-dampers-arbs, formula1.com (programa dos treinos livres)
As doses sao um ponto de partida de engenheiro, nao medidas do jogo: por isso o app compara as voltas depois.
"""
import re

# (parametro, eixo): (grupo, {dimensao: efeito de subir uma dose})
EFEITOS = {
    ("asa", "frente"): ("aero", dict(meio_rapido=3, entrada=1, meio_lento=.5, saida=.4, reta=-.6, freada=-.4)),
    ("asa", "tras"): ("aero", dict(meio_rapido=-3, entrada=-1, meio_lento=-.5, saida=-1, tracao=1, reta=-2, freada=1)),
    ("barra", "frente"): ("barras", dict(entrada=-1, meio_lento=-2, meio_rapido=-1.4, saida=-.6, resposta=1.5, absorve=-.5)),
    ("barra", "tras"): ("barras", dict(entrada=.7, meio_lento=2, meio_rapido=1.3, saida=1.5, tracao=-1.4, resposta=.5,
                                       absorve=-.4)),
    ("mola", "frente"): ("molas", dict(entrada=-1, meio_lento=-1.5, meio_rapido=-.6, saida=-.3, resposta=1, folga_f=1.3,
                                       absorve=-1.4)),
    ("mola", "tras"): ("molas", dict(entrada=.4, meio_lento=1.4, meio_rapido=.6, saida=1.5, tracao=-2, folga_t=1.3,
                                     absorve=-1.2)),
    ("mola3", "frente"): ("mola3", dict(meio_rapido=-.6, entrada=-.3, folga_f=2, absorve=-1)),
    ("mola3", "tras"): ("mola3", dict(meio_rapido=.5, tracao=-.8, folga_t=2, absorve=-.8)),
    ("altura", "frente"): ("altura", dict(meio_rapido=-1.4, entrada=-.7, meio_lento=-.4, folga_f=3, freada=.5, absorve=.4)),
    ("altura", "tras"): ("altura", dict(meio_rapido=1.4, entrada=1, meio_lento=.5, folga_t=3, freada=-1, absorve=.4)),
    ("freio_dist", None): ("freio", dict(entrada=-2, freada=2, trava_f=2.5, trava_t=-2.5)),
    ("freio_pressao", None): ("freio", dict(trava_f=1.2, trava_t=1.2, forca_freio=2.5)),
    ("freio_motor", None): ("freio_motor", dict(entrada=-1, freada=1.3, trava_t=-1.3)),  # numero maior segura menos
    ("dif_coast", None): ("dif_entrada", dict(entrada=2, meio_lento=.5, freada=-1.5, trava_t=.4)),   # angulo maior trava menos
    ("dif_power", None): ("dif_saida", dict(empurra=-2, solta=-2, tracao=-.8)),
    ("dif_preload", None): ("dif_preload", dict(entrada=-1.2, meio_lento=-1, empurra=.7, tracao=.8, freada=1)),
    ("convergencia", "frente"): ("geometria", dict(resposta=-1.6, entrada=-.8, freada=.3)),
    ("convergencia", "tras"): ("geometria", dict(entrada=-.7, meio_lento=-.6, saida=-1, solta=-.6, freada=1, reta=-.2)),
    ("amort_comp_lenta", "frente"): ("amort_f", dict(entrada=-1, saida=.2, resposta=.8)),
    ("amort_ret_lenta", "frente"): ("amort_f", dict(entrada=-.3, saida=.8, empurra=-.4, quica=-1)),
    ("amort_comp_lenta", "tras"): ("amort_t", dict(saida=-.8, entrada=.3, tracao=-.3)),
    ("amort_ret_lenta", "tras"): ("amort_t", dict(entrada=1, freada=-.6, saida=-.2, quica=-1.6)),
    ("amort_comp_rapida", "frente"): ("rapidos_f", dict(absorve=-2)),
    ("amort_comp_rapida", "tras"): ("rapidos_t", dict(absorve=-2, tracao=-.3)),
    ("batente", "frente"): ("batente", dict(folga_f=1.5, meio_rapido=-.5, absorve=-.6)),
    ("batente", "tras"): ("batente", dict(folga_t=1.5, meio_rapido=.4, absorve=-.6)),
    ("peso_long", None): ("peso", dict(tracao=-1.2, empurra=.5)),          # numero maior = mais peso na frente
    ("marcha_final", None): ("cambio", dict(aceleracao=2, fim_de_reta=-2)),   # numero maior = mais curta
    ("radiador", None): ("radiador", dict(reta=-.8)),
}
# os dois eixos juntos: muda o carro inteiro sem mexer no equilibrio
for _p, _g in (("asa", "aero"), ("altura", "altura"), ("mola", "molas"), ("barra", "barras")):
    _f, _t = EFEITOS[(_p, "frente")][1], EFEITOS[(_p, "tras")][1]
    _soma = {k: round(_f.get(k, 0) + _t.get(k, 0), 2) for k in {**_f, **_t}}
    EFEITOS[(_p, "os dois")] = (_g, {k: v for k, v in _soma.items() if abs(v) >= .3 or k not in
                                     ("entrada", "meio_lento", "meio_rapido", "saida")})
RENDE = .5   # uma dose sozinha nao resolve: o alvo pede varias mudancas somadas
EQUILIBRIO = ("entrada", "meio_lento", "meio_rapido", "saida")
# o que nao se quer estragar sem querer, e quanto pesa
CUIDADO = dict(tracao=.35, freada=.35, absorve=.2, reta=.25, folga_f=.25, folga_t=.25, trava_f=-.5, trava_t=-.5,
               empurra=-.4, solta=-.5, resposta=.1, quica=-.3)

# tamanho da dose: (minimo, fracao do valor atual)
DOSES = {
    "asa": (1, .08), "barra": (1, .12), "mola": (1, .08), "mola3": (1, .10), "altura": (2, .05), "freio_dist": (1, 0),
    "freio_pressao": (3, 0), "freio_motor": (1, 0), "dif_coast": (6, 0), "dif_power": (6, 0), "dif_preload": (10, .15),
    "convergencia": (.1, 0), "camber": (.3, 0), "pressao_pneu": (.04, 0), "amort_comp_lenta": (1, .12),
    "amort_ret_lenta": (1, .12), "amort_comp_rapida": (1, .15), "amort_ret_rapida": (1, .12), "batente": (2, 0),
    "peso_long": (.5, 0), "marcha_final": (.1, .025), "radiador": (10, 0), "duto_freio": (10, 0),
}
LIMITES = {"freio_motor": (0, 5), "dif_coast": (25, 89), "dif_power": (25, 89), "freio_dist": (48, 68), "camber": (-5, 0),
           "freio_pressao": (60, 100), "convergencia": (-1, 1), "radiador": (0, 100), "duto_freio": (0, 100),
           "dif_preload": (0, 400)}
INTENSIDADE = {"leve": (1, 1.0, 3), "medio": (1.6, 1.3, 4), "forte": (2.4, 1.8, 5)}  # alvo, dose, quantas mudancas

MOTIVOS = {
    "entrada": ("ajuda a girar na entrada", "segura a traseira na entrada"),
    "meio_lento": ("mais frente no meio de curva lenta", "mais traseira no meio de curva lenta"),
    "meio_rapido": ("mais frente em curva rapida", "mais traseira em curva rapida"),
    "saida": ("menos frente aberta na saida", "traseira mais presa na saida"),
    "empurra": ("", "a frente nao abre ao acelerar"), "solta": ("", "a traseira nao escapa de uma vez ao acelerar"),
    "tracao": ("mais tracao", ""), "freada": ("freada mais estavel", ""), "reta": ("menos arrasto na reta", ""),
    "absorve": ("engole melhor zebra e ondulacao", ""), "resposta": ("resposta mais rapida", "resposta mais calma"),
    "folga_f": ("a frente nao raspa", ""), "folga_t": ("a traseira nao raspa", ""),
    "trava_f": ("", "a dianteira trava menos"), "trava_t": ("", "a traseira trava menos"),
    "forca_freio": ("freia mais forte", ""), "quica": ("", "controla o balanco do carro"),
    "fim_de_reta": ("sai do limitador no fim da reta", ""), "aceleracao": ("acelera melhor", ""),
}


def alvo(sintoma, fase=None, velocidade=None):
    """Problema contado pelo piloto virado em alvo: o que o carro precisa ganhar em cada dimensao."""
    def giro(s):
        meio = {"baixa": {"meio_lento": 1}, "alta": {"meio_rapido": 1}}.get(velocidade, {"meio_lento": .7, "meio_rapido": .7})
        if fase == "entrada":
            r = {"entrada": 1.2}
            if velocidade == "alta":
                r["meio_rapido"] = .7
        elif fase == "meio":
            r = {k: v * 1.3 for k, v in meio.items()}
        elif fase == "saida":
            r = {"saida": .9, "empurra" if s > 0 else "solta": -.7 * s}
            if velocidade == "alta":
                r["meio_rapido"] = .6
        else:
            r = {"entrada": .6, "saida": .5, **meio}
        r = {k: (v * s if k != "solta" else -abs(v)) for k, v in r.items()}
        if "empurra" in r:
            r["empurra"] = -abs(r["empurra"])
        return r
    fixos = {
        "patinando_na_saida": {"tracao": 1.4, "saida": -.4, **({"meio_rapido": -.5} if velocidade == "alta" else {})},
        "travando_a_frente": {"trava_f": -1.3}, "travando_a_traseira": {"trava_t": -1.3, "freada": .5},
        "instavel_na_freada": {"freada": 1.3, "entrada": -.6, "trava_t": -.4},
        "freando_pouco": {"forca_freio": 1.2}, "sem_velocidade_de_reta": {"reta": 1.4},
        "raspando_no_chao": {"folga_f": 1.1, "folga_t": 1.1}, "quicando": {"quica": -1.3, "absorve": .5},
        "ruim_nas_zebras": {"absorve": 1.5}, "lento_para_responder": {"resposta": 1.3, "entrada": .5},
        "nervoso_demais": {"resposta": -.6, "freada": .7, "entrada": -.7, "saida": -.6},
        "batendo_no_limitador": {"fim_de_reta": 1}, "marchas_longas_demais": {"aceleracao": 1},
    }
    if sintoma == "saindo_de_frente":
        return giro(1)
    if sintoma == "saindo_de_traseira":
        return giro(-1)
    return dict(fixos.get(sintoma, {}))


SINTOMAS = ("saindo_de_frente", "saindo_de_traseira", "patinando_na_saida", "travando_a_frente", "travando_a_traseira",
            "instavel_na_freada", "freando_pouco", "sem_velocidade_de_reta", "batendo_no_limitador", "marchas_longas_demais", "raspando_no_chao",
            "quicando", "ruim_nas_zebras", "lento_para_responder", "nervoso_demais", "pneu_frio", "pneu_superaquecendo",
            "chuva")


def _nota(resto, ef, sentido, dose, inicial):
    """Quanto essa mudanca aproxima o carro do alvo, descontando o que estraga."""
    ganho = custo = 0.0
    for dim, v in ef.items():
        v = v * sentido * dose * RENDE
        if dim in inicial:
            a = resto.get(dim, 0.0)
            g = abs(a) - abs(a - v)           # passar do alvo tambem conta contra
            ganho += g if g < 0 or v * inicial[dim] > 0 or dim in EQUILIBRIO else 0
        elif dim in EQUILIBRIO:
            custo += .3 * abs(v)
        elif dim in CUIDADO:
            custo += max(0.0, -v * CUIDADO[dim])
    return ganho - custo


# na chuva a receita e conhecida: carro mais alto, mais macio, com mais asa e freio um pouco mais atras
CHUVA = [("asa", "os dois", 1, "mais apoio para a agua"), ("altura", "os dois", 1, "nao encosta na agua"),
         ("barra", "os dois", -1, "carro mais macio e com mais tracao"), ("mola", "os dois", -1, "mais aderencia no molhado"),
         ("freio_dist", None, -1, "a dianteira trava mais facil no molhado")]


def montar_pacote(problemas, disponivel, bloqueados=(), evitar=(), proibidos=()):
    """problemas: [{sintoma, fase, velocidade, intensidade}]. disponivel(param, eixo) -> bool.
    bloqueados/evitar: {(param, eixo, sentido)} que ja pioraram sozinhos / dentro de um pacote.
    Devolve [{param, eixo, sentido, dose, por_que}] na ordem de importancia."""
    if any(p.get("sintoma") == "chuva" for p in problemas):
        return [{"param": p, "eixo": e, "sentido": s, "dose": 1.5, "por_que": m} for p, e, s, m in CHUVA
                if all(disponivel(p, x) for x in (("frente", "tras") if e == "os dois" else (e,)))]
    resto, dose, maximo = {}, 1.0, 0
    for p in problemas:
        esc, ds, n = INTENSIDADE.get(p.get("intensidade") or "medio", INTENSIDADE["medio"])
        for dim, v in alvo(p.get("sintoma"), p.get("fase"), p.get("velocidade")).items():
            resto[dim] = resto.get(dim, 0.0) + v * esc * 2.8
        dose, maximo = max(dose, ds), max(maximo, n)
    resto = {k: v for k, v in resto.items() if abs(v) > .2}
    inicial = dict(resto)
    if len(problemas) > 1:
        maximo = min(6, maximo + 1)
    pacote, grupos = [], set()
    while resto and len(pacote) < maximo:
        melhor = None
        for (param, eixo), (grupo, ef) in EFEITOS.items():
            # barras, molas e asa podem mexer nos dois eixos; o resto, um ajuste por grupo
            pontas = ("frente", "tras") if eixo == "os dois" else (eixo,)
            if grupo in ("aero", "barras", "molas", "mola3", "altura"):
                g = {(grupo, x) for x in pontas}
            else:
                g = {(grupo, None)}
            if g & grupos or param in proibidos or not all(disponivel(param, x) for x in pontas):
                continue
            for s in (1, -1):
                if any((param, x, s) in bloqueados for x in pontas):
                    continue
                if not any(dim in inicial and v * s * inicial[dim] > 0 for dim, v in ef.items()):
                    continue  # nao ajuda em nada do que ele pediu
                n = _nota(resto, ef, s, dose, inicial) * (.4 if any((param, x, s) in evitar for x in pontas) else 1)
                if any(m["param"] == param for m in pacote):
                    n *= .8  # prefere variar a ferramenta a mexer nas duas pontas da mesma
                if n > .1 and (melhor is None or n > melhor[0]):
                    melhor = (n, param, eixo, s, g, ef)
        if not melhor:
            break
        _, param, eixo, s, g, ef = melhor
        uteis = sorted(((v * s * dose, dim) for dim, v in ef.items()
                        if dim in inicial and v * s * inicial[dim] > 0), key=lambda x: -abs(x[0]))
        pq = [MOTIVOS[dim][0 if v > 0 else 1] for v, dim in uteis[:2] if dim in MOTIVOS]
        pacote.append({"param": param, "eixo": eixo, "sentido": s, "dose": dose, "por_que": " e ".join(x for x in pq if x)})
        grupos |= g
        for dim in inicial:
            if dim in ef:
                resto[dim] = resto.get(dim, 0.0) - ef[dim] * s * dose * RENDE
        if max(abs(v) for v in resto.values()) < .5:
            break
    return pacote


def _casas(texto):
    m = re.search(r"\d+(?:[.,](\d+))?", texto)
    return len(m.group(1) or "") if m else 0


def valor_novo(param, texto, sentido, dose):
    """Valor de destino (numero) partindo do texto da tela, com dose que cresce com o valor atual."""
    m = re.search(r"[-+]?\d+(?:[.,]\d+)?", str(texto).replace("\u2212", "-"))
    if not m or param not in DOSES:
        return None
    v = float(m.group().replace(",", "."))
    minimo, fracao = DOSES[param]
    if param == "pressao_pneu" and "psi" in str(texto).lower():
        minimo = .6
    elif param == "pressao_pneu" and v > 50:  # kPa
        minimo = 4
    passo = max(minimo, abs(v) * fracao) * dose
    casas = _casas(m.group())
    passo = max(round(passo, casas), 10 ** -casas)
    novo = v + sentido * passo
    lo, hi = LIMITES.get(param, (None, None))
    if lo is not None:
        novo = min(max(novo, min(lo, v)), max(hi, v))
    elif param != "camber" and v >= 0:
        novo = max(novo, 0)
    novo = round(novo, casas)
    return None if novo == round(v, casas) else novo


# resumo que vai junto com a resposta da ferramenta, para a IA explicar e conversar como engenheiro
PRINCIPIOS = [
    "Curva rapida se resolve com asa e altura; curva lenta com barras, molas e diferencial; entrada com freio, "
    "diferencial sem acelerador e amortecedor; saida com traseira mais macia, diferencial e barra traseira.",
    "Amaciar um eixo da aderencia a ele em curva lenta; em carro com muita asa, mola mole demais deixa a altura variar e "
    "o carro perde apoio em curva rapida.",
    "Diferencial: angulo menor trava mais. Travar ao acelerar da tracao, mas empurra a frente e pode soltar de uma vez; "
    "travar sem acelerador estabiliza a freada, mas sai de frente na entrada.",
    "Pneu de fora mais quente por fora pede mais camber; meio mais quente que as bordas pede menos pressao. So mexa em "
    "camber e pressao com temperatura de volta completa.",
    "Compare sempre com os mesmos litros e pneu parecido, 3 voltas limpas. Se piorou, desfaca o pacote inteiro.",
    "Na chuva: pressao e altura maiores, barras e molas mais macias, mais asa nos dois eixos.",
]
