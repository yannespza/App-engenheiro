"""Le e muda os valores na tela de acerto do AMS2, sozinho (v0.18).

- LeitorTela: transforma a captura da janela do jogo em linhas (ajuste, eixo, valor, posicao). Usa OCR local
  (RapidOCR), entao nao depende do Gemini nem de internet.
- Piloto do mouse (Mao): troca de aba, clica nas setas de cada ajuste e le de novo para conferir. So trabalha com o
  AMS2 na frente e a tela de acerto aberta. Para na hora se o piloto mexer no mouse, trocar de janela ou sair do box.
  Nunca clica em Redefinir, Feito ou Voltar.

O desenho da tela e o mesmo em qualquer resolucao: tres colunas com faixas de titulo. As medidas abaixo sao de uma
tela de 1456x819 e crescem com a altura da janela, centradas na largura.
"""
import difflib
import re
import sys
import threading
import time

import acerto_carro as ac

BASE_L, BASE_A = 1456, 819
COLUNAS = ((62, 505), (506, 950), (951, 1395))
ABAS_Y = (84, 122)
CORPO_Y = (134, 648)            # o fim muda com a aba: acima do quadro de ajuda (LeitorTela._fundo)
ESQ_SETA, DIR_SETA = 239, 422   # da borda esquerda da coluna ate o meio de cada seta
CENTRO_VALOR = 332
ABAS_X_MAX = 925                # depois disso sao os botoes Redefinir e Feito


class Parou(Exception):
    """Motivo, em portugues, para o engenheiro contar ao piloto."""


_ocr = None
_trava_ocr = threading.Lock()


def _motor():
    global _ocr
    with _trava_ocr:
        if _ocr is None:
            from rapidocr_onnxruntime import RapidOCR
            _ocr = RapidOCR(intra_op_num_threads=2, inter_op_num_threads=1)
        return _ocr


def tem_ocr():
    try:
        _motor()
        return True
    except Exception:
        return False


def autoteste():
    """O leitor local le um numero desenhado na hora? Nao abre o jogo nem toca no mouse."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGB", (220, 48), (40, 40, 44))
    ImageDraw.Draw(img).text((30, 6), "56.0 / 44.0", font=ImageFont.load_default(28), fill="white")
    try:
        r, _ = _motor()(_np(img), use_det=False, use_cls=False)
        return "56.0" in r[0][0] and "44.0" in r[0][0]
    except Exception as e:
        print("leitor de tela:", type(e).__name__, e)
        return False


def _np(img):
    import numpy
    return numpy.asarray(img.convert("RGB"))[:, :, ::-1]


def junto(s):
    """Texto para comparar: sem acento, sem espaco, sem pontuacao (o OCR cola as palavras)."""
    return re.sub(r"[^a-z0-9/]", "", ac._norm(s))


# como o OCR devolve cada nome, e o nome certo para falar e guardar. A ordem importa.
ROTULOS = [
    ("Composto de pneu", r"composto"), ("Pressão do pneu", r"press.*pneu"), ("Pressão do freio", r"press.*freio"),
    ("Distr. Freio (F/T)", r"distr.*freio"), ("Duto do freio frontal", r"duto.*(front|diant)"),
    ("Duto do freio traseiro", r"duto.*tras"), ("Asa dianteira", r"asadiant"), ("Asa traseira", r"asatras"),
    ("Distribuição peso longitudinal", r"distr.*pesolong"), ("Distribuição peso lateral", r"distr.*pesolat"),
    ("Elevador de peso", r"elevador"), ("Ângulo de caster", r"caster"), ("Ângulo de cambagem", r"cambag|camber"),
    ("Distância do solo", r"dist.nciadosolo|distanciadosolo"), ("3ª Mola", r"^3.{0,2}mola"),
    ("Elasticidade da mola", r"elasticidade|mola$"), ("Casquilho", r"casquilho"),
    ("Compressão suave", r"compress.*suave"), ("Compress. rígida", r"compress.*r.gida"),
    ("Retorno lento", r"retorno.*lento"), ("Retorno rápido", r"^retor.*(r.p|ran|r.*id)"),
    ("Trava da direção", r"travadadire"), ("Ângulo de convergência", r"converg"),
    ("Barra antirrolagem", r"barraanti"), ("Mapa do combustível", r"mapa"), ("Combustível", r"^combust"),
    ("Limitador de giro", r"limitador"), ("Abertura do radiador", r"radiador"),
    ("Frenagem do motor", r"fren.*motor"), ("Marcha final", r"marchafinal"), ("Pré-carga", r"pr.carga"),
    ("Embreagem LSD", r"embreagem"), ("Embreagens", r"embreagens"), ("Rampa desacelerar", r"rampad"),
    ("Rampa acelerar", r"rampaa"), ("Pressão de aceleração", r"press.*acelera"), ("Controle de tração", r"controle.*tra"),
    ("Freios ABS", r"abs$"), ("Câmbio automático", r"c.mbio"), ("Spool", r"^spool"), ("LSD dentado", r"lsddent"),
    ("Distribuição, Power", r"distr.*power"), ("Distribuição, Coast", r"distr.*coast"), ("LSD viscoso", r"lsdvisc"),
    ("Bloqueio viscoso", r"bloqueio"), ("Ratcheting", r"ratchet"), ("Velocidade de reação", r"velocidade.*rea"),
    ("Amortecimento", r"^amorteci"),
]
_RX = [(nome, re.compile(rx)) for nome, rx in ROTULOS]
_JUNTOS = {junto(nome): nome for nome, _ in ROTULOS}


def nome_certo(texto):
    j = junto(texto)
    m = re.match(r"^([1-8]).{0,2}marcha$", j)
    if m:
        return f"{m.group(1)}ª Marcha"
    achado = next((n for n, rx in _RX if rx.search(j)), None)
    if achado:
        return achado
    parecido = difflib.get_close_matches(j, _JUNTOS, n=1, cutoff=0.7)   # letra trocada pelo OCR
    return _JUNTOS[parecido[0]] if parecido else texto.strip()


def _eixo_do_titulo(t, coluna):
    j = junto(t)
    if "diferenc" in j and "tras" in j:
        return "carro"      # quase todo carro so tem este; o dianteiro aparece apagado
    lado = "E" if "esquerd" in j else "D" if "direit" in j else ""
    if "diant" in j or "front" in j:
        return f"D{lado}" if lado else "frente"
    if "tras" in j:
        return f"T{lado}" if lado else "tras"
    return "carro"


def valor_certo(v, nome=""):
    """Arruma o que o OCR costuma errar em numero e unidade."""
    v = v.strip().replace("\u2103", "°C").replace(",", ".")
    if v in ("\u3002", ".", "o", "O", "D", "Q", "\u53e3", "\u3007"):   # um zero sozinho
        return "0"
    if re.search(r"\d", v) or re.fullmatch(r"[OoIl|SB.%]+", v):
        v = re.sub(r"(?<![A-Za-z])[oO](?=[\d.%]|$)|(?<=[\d.])[oO]", "0", v)
        v = re.sub(r"(?<![A-Za-z])[lI|](?=[\d.])|(?<=[\d.])[lI|](?![A-Za-z])", "1", v)
        v = re.sub(r"\s*/\s*", " / ", v)
        v = re.sub(r"(?<=\d)\s*(bar|psi|kPa)\b", r" \1", v)
        v = re.sub(r"(?<=\d)\s*graus?\b", "°", v)
        v = re.sub(r"(?<=\d)\s*L\s*\((\d+)\s*voltas?\)", r"L (\1 voltas)", v)
        if nome.startswith("Rampa") and re.fullmatch(r"\d{3}", v):
            v = v[:2] + "°"     # o sinal de grau lido como zero: a rampa vai de 25 a 89
    return v


class Linha:
    __slots__ = ("nome", "eixo", "titulo", "valor", "coluna", "y", "ativo")

    def __init__(self, nome, eixo, titulo, valor, coluna, y, ativo):
        self.nome, self.eixo, self.titulo, self.valor = nome, eixo, titulo, valor
        self.coluna, self.y, self.ativo = coluna, y, ativo

    def __repr__(self):
        return f"{self.nome}|{self.eixo}|{self.valor}"


class Tela:
    """O que apareceu numa captura. Coordenadas na medida base de 1456x819."""

    def __init__(self, abas, linhas, aberta):
        self.abas, self.linhas, self.aberta = abas, linhas, aberta   # abas: [(nome, x, y)]

    def para_leitura(self):
        """Mesmo formato que a leitura pelo Gemini."""
        return {"e_tela_de_acerto": True, "aba_aberta": self.aberta, "abas_visiveis": [a[0] for a in self.abas],
                "itens": [{"nome": x.nome, "eixo": x.eixo, "valor": x.valor} for x in self.linhas if x.valor]}


class LeitorTela:
    def __init__(self, motor=None):
        self._m = motor

    def _ler(self, img, **k):
        r, _ = (self._m or _motor())(_np(img), **k)
        return r or []

    @staticmethod
    def base(img):
        """Recorta para a medida base (16:9 no meio da janela) e devolve (imagem, escala, deslocamento x)."""
        s = img.height / BASE_A
        x0 = round((img.width - BASE_L * s) / 2)
        if x0:
            img = img.crop((x0, 0, img.width - x0, img.height))
        return img, s, x0

    def ler(self, img):
        """Tela com as linhas da aba aberta, ou None se nao e a tela de acerto."""
        img, s, _ = self.base(img)
        # a parte util da tela, sempre no mesmo tamanho para o OCR
        k = 1.37     # o OCR trabalha com no maximo 2000 pixels de lado
        topo, fundo = 80, self._fundo(img, s)
        pedaco = img.crop((0, round(topo * s), img.width, round(fundo * s))).resize(
            (round(BASE_L * k), round((fundo - topo) * k)))
        textos = []
        for caixa, texto, conf in self._ler(pedaco, use_cls=False):
            x1, y1 = min(p[0] for p in caixa) / k, min(p[1] for p in caixa) / k + topo
            x2, y2 = max(p[0] for p in caixa) / k, max(p[1] for p in caixa) / k + topo
            textos.append((x1, x2, (y1 + y2) / 2, texto.strip(), float(conf)))
        abas = [(self._nome_aba(t), (x1 + x2) / 2, y) for x1, x2, y, t, _ in textos
                if ABAS_Y[0] <= y <= ABAS_Y[1] and x2 < ABAS_X_MAX and len(junto(t)) > 3]
        if len(abas) < 2 or not any("suspens" in junto(a[0]) for a in abas):
            return None
        linhas = []
        for c, (cx1, cx2) in enumerate(COLUNAS):
            linhas += self._coluna(img, s, c, cx1, cx2, [t for t in textos if cx1 - 4 <= t[0] and t[1] <= cx2 + 4
                                                         and CORPO_Y[0] <= t[2] <= fundo])
        if not linhas:
            return None
        return Tela(abas, linhas, self._aba_aberta(img, s, abas))

    @staticmethod
    def _fundo(img, s):
        """Onde acaba a lista de ajustes: logo acima do quadro de ajuda, que tem uma bolinha verde no canto."""
        faixa = img.crop((round(80 * s), round(480 * s), round(100 * s), round(700 * s))).convert("RGB").resize((20, 220))
        r, g, b = (faixa.getchannel(k).tobytes() for k in "RGB")
        for y in range(220):
            verdes = sum(g[i] > 110 and r[i] < 70 and b[i] < 70 for i in range(y * 20, y * 20 + 20))
            if verdes >= 6:
                return min(CORPO_Y[1], 480 + y - 12)
        return CORPO_Y[1]

    def realcada(self, img, s, coluna, y):
        """A linha sob o mouse fica branca. So nela as setas aceitam clique."""
        x0 = COLUNAS[coluna][0]
        r = img.crop((round((x0 + 200) * s), round((y - 6) * s), round((x0 + 225) * s), round((y + 6) * s))).convert("L")
        return sum(r.tobytes()) / (r.width * r.height) > 170

    def aberta(self, img):
        """Olhada rapida: as abas do acerto estao na tela?"""
        img, s, _ = self.base(img)
        faixa = img.crop((round(40 * s), round(80 * s), round(ABAS_X_MAX * s), round(126 * s))).resize((885, 46))
        j = junto(" ".join(t[1] for t in self._ler(faixa, use_cls=False)))
        return "suspens" in j and ("potencia" in j or "pneus" in j)

    @staticmethod
    def _nome_aba(t):
        j = junto(t)
        for rx, n in (("pneus", "Pneus / Freios / Chassi"), ("suspens", "Suspensão"), ("potencia", "Trem de potência"),
                      ("avan", "Setup avançado")):
            if rx in j:
                return n
        return t

    @staticmethod
    def _aba_aberta(img, s, abas):
        """A aba aberta tem fundo azul-escuro; as outras sao cinza."""
        def azul(a):
            x, y = a[1], a[2]
            faixa = img.crop((round((x - 40) * s), round((y - 16) * s), round((x + 40) * s), round((y - 11) * s)))
            r, g, b = [sum(faixa.getchannel(k).tobytes()) / (faixa.width * faixa.height) for k in "RGB"]
            return b - max(r, g)
        return max(abas, key=azul)[0]

    def _coluna(self, img, s, c, cx1, cx2, textos):
        meio = (cx1 + cx2) / 2
        titulos, rotulos, valores = [], [], []
        for x1, x2, y, t, conf in sorted(textos, key=lambda t: t[2]):
            if x1 - cx1 < 45 and len(junto(t)) > 3:
                # nome e valor podem vir colados numa caixa so
                rotulos.append([x1, x2, y, t])
            elif abs((x1 + x2) / 2 - meio) < 25 and re.sub(r"[^A-Za-z]", "", t).isupper() and len(t) > 3:
                titulos.append((y, t))
            else:
                valores.append((x1, x2, y, t))
        linhas = []
        for x1, x2, y, t in rotulos:
            if "configurac" in junto(t):
                continue
            perto = [v for v in valores if abs(v[2] - y) < 9 and v[0] > cx1 + ESQ_SETA - 6 and v[1] < cx1 + DIR_SETA + 22]
            valor = " ".join(v[3] for v in sorted(perto))
            titulo = next((tt for ty, tt in reversed(titulos) if ty < y), "")
            if not valor:
                valor = self.valor_em(img, s, c, y)
            nome = nome_certo(t)
            eixo = _eixo_do_titulo(titulo, c)
            if eixo == "carro":  # "Duto do freio frontal", "Asa traseira"
                eixo = {"frente": "frente", "tras": "tras"}.get(ac._eixo_item({"nome": nome, "eixo": "carro"}), "carro")
            linhas.append(Linha(nome, eixo, titulo, valor_certo(valor, nome), c, y, bool(valor)))
        return linhas

    def valor_em(self, img, s, coluna, y):
        """Le so o valor de uma linha (rapido, e nao perde numero de um digito)."""
        x0 = COLUNAS[coluna][0]
        r = img.crop((round((x0 + ESQ_SETA + 14) * s), round((y - 9.5) * s), round((x0 + DIR_SETA - 12) * s), round((y + 9.5) * s)))
        # apara as laterais vazias: o OCR estica o recorte e numero curto some
        cinza = r.convert("L")
        lo, hi = cinza.getextrema()
        if hi - lo < 60:
            return ""
        claro_no_escuro = sum(cinza.histogram()[128:]) < r.width * r.height / 2
        m = cinza.point(lambda v: 255 if (v > (lo + hi) / 2) == claro_no_escuro else 0)
        # so o miolo, para nao contar a linha que separa os ajustes
        miolo = m.crop((0, round(3 * s), m.width, m.height - round(3.5 * s)))
        cx = miolo.getbbox()
        if not cx:
            return ""
        folga = round(8 * s)
        r = r.crop((max(0, cx[0] - folga), 0, min(r.width, cx[2] + folga), r.height))
        r = r.resize((max(24, round(r.width * 48 / r.height)), 48))
        lido = self._ler(r, use_det=False, use_cls=False)
        return valor_certo(lido[0][0]) if lido else ""


# ---------------------------------------------------------------- mouse
class MouseWindows:
    """Mouse de verdade, em pixels da tela, relativo a janela do jogo."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.u = ctypes.WinDLL("user32")
        self.ct, self.wt = ctypes, wintypes
        self.u.GetForegroundWindow.restype = wintypes.HWND
        self.u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]

    def preparar(self):
        ac._dpi_real(self.u)

    def _origem(self):
        p = self.wt.POINT(0, 0)
        self.u.ClientToScreen(self.u.GetForegroundWindow(), self.ct.byref(p))
        return p.x, p.y

    def onde(self):
        p = self.wt.POINT()
        self.u.GetCursorPos(self.ct.byref(p))
        ox, oy = self._origem()
        return p.x - ox, p.y - oy

    def mover(self, x, y):
        ox, oy = self._origem()
        self.u.SetCursorPos(ox + x, oy + y)
        self.u.mouse_event(1, 1, 0, 0, 0)     # o jogo so percebe o cursor quando ha movimento
        self.u.mouse_event(1, -1, 0, 0, 0)

    def clicar(self):
        self.u.mouse_event(2, 0, 0, 0, 0)
        time.sleep(0.10)        # testado no jogo: clique instantaneo se perde
        self.u.mouse_event(4, 0, 0, 0, 0)


class Mao:
    """Muda valores na tela de acerto. Um trabalho por vez, na thread de quem chamou."""
    PAUSA_CLIQUE = 0.10
    PAUSA_TELA = 0.45
    MAX_CLIQUES = 90

    def __init__(self, jogo_em_foco, pode_mexer, capturar=None, mouse=None, leitor=None, log=print):
        self.jogo_em_foco, self.pode_mexer = jogo_em_foco, pode_mexer   # pode_mexer() -> motivo para nao mexer, ou None
        self.capturar = capturar or ac.capturar_jogo
        self.mouse = mouse or (MouseWindows() if sys.platform == "win32" else None)
        self.leitor = leitor or LeitorTela()
        self.log = log
        self.cancelar = threading.Event()
        self._ult = None

    # -------------------------------------------------------- basico
    def _conferir(self):
        if self.cancelar.is_set():
            raise Parou("voce pediu para parar")
        if not self.jogo_em_foco():
            raise Parou("o jogo saiu da frente")
        motivo = self.pode_mexer()
        if motivo:
            raise Parou(motivo)
        if self._ult is not None:
            x, y = self.mouse.onde()
            if abs(x - self._ult[0]) + abs(y - self._ult[1]) > 60:
                raise Parou("voce mexeu no mouse, entao devolvi o controle")

    def _foto(self):
        self._conferir()
        try:
            img = self.capturar()
        except (ac.SemTela, OSError) as e:
            raise Parou(f"nao consegui ver a tela do jogo ({e})") from e
        self._s = img.height / BASE_A
        self._x0 = round((img.width - BASE_L * self._s) / 2)
        return img

    def _ir(self, x, y):
        """Coordenadas na medida base."""
        self._conferir()
        p = round(x * self._s + self._x0), round(y * self._s)
        self.mouse.mover(*p)
        self._ult = p

    def ver(self):
        t = self.leitor.ler(self._foto())
        if t is None:
            raise Parou("a tela de acerto nao esta aberta")
        return t

    def abrir_aba(self, nome, tela=None):
        tela = tela or self.ver()
        for _ in range(3):
            if junto(tela.aberta) == junto(nome):
                return tela
            aba = next((a for a in tela.abas if junto(a[0]) == junto(nome)), None)
            if not aba:
                raise Parou(f"nao achei a aba {nome}")
            self._ir(aba[1] - 12, aba[2])
            time.sleep(0.10)
            self._ir(aba[1], aba[2])
            time.sleep(0.20)
            self.mouse.clicar()
            time.sleep(self.PAUSA_TELA)
            tela = self.ver()
        if junto(tela.aberta) == junto(nome):
            return tela
        raise Parou(f"cliquei na aba {nome} e ela nao abriu")

    def ler_tudo(self):
        """Passa por todas as abas sozinho. Devolve a lista de telas."""
        self._ult = None
        tela = self.ver()
        telas = [tela]
        for nome in [a[0] for a in tela.abas]:
            if junto(nome) != junto(telas[0].aberta):
                tela = self.abrir_aba(nome, tela)
                telas.append(tela)
        return telas

    # -------------------------------------------------------- um valor
    def _valor(self, linha):
        img, s, _ = self.leitor.base(self._foto())
        return valor_certo(self.leitor.valor_em(img, s, linha.coluna, linha.y), linha.nome)

    def _firme(self, linha):
        """Le ate duas leituras seguidas baterem."""
        ant = None
        for _ in range(6):
            v = self._valor(linha)
            if v and v == ant:
                return v
            ant = v
            time.sleep(0.07)
        raise Parou(f"nao consegui ler o valor de {linha.nome}")

    def _apontar(self, linha, x):
        """Poe o mouse na seta e confere que o jogo realcou a linha: logo depois de trocar de aba ele ignora
        o primeiro movimento, e os cliques se perdem."""
        for i in range(5):
            if i:
                self._ir(COLUNAS[linha.coluna][0] + CENTRO_VALOR, linha.y + (3 if i % 2 else -3))
                time.sleep(0.12)
            self._ir(x, linha.y)
            time.sleep(0.12 + 0.08 * i)
            img, s, _ = self.leitor.base(self._foto())
            if self.leitor.realcada(img, s, linha.coluna, linha.y):
                return
        raise Parou(f"o jogo nao aceitou o mouse em {linha.nome}")

    def _clicar_seta(self, linha, sentido, vezes=1):
        self._apontar(linha, COLUNAS[linha.coluna][0] + (DIR_SETA if sentido > 0 else ESQ_SETA))
        for _ in range(vezes):
            self._conferir()
            self.mouse.clicar()
            time.sleep(self.PAUSA_CLIQUE)
        time.sleep(0.12)

    def ajustar(self, linha, destino, esperado=None):
        """Leva o ajuste ate o numero de destino. Devolve (antes, depois, destino) lidos na tela.
        Se a tela nao mostra o valor esperado (acerto trocado), aplica a mesma diferenca sobre o que esta la."""
        self._primeiro, self.no_limite = None, False
        antes = texto = self._primeiro = self._firme(linha)
        v = ac._numero(texto)
        if v is not None and esperado is not None and abs(v - esperado) > 1e-6:
            destino = v + (destino - esperado)
        if v is None:
            raise Parou(f"{linha.nome} mostra '{texto}', que nao e um numero")
        cliques, passo, parado = 0, None, 0
        inverte = 1     # em alguns ajustes a seta da direita pode diminuir o numero
        while abs(destino - v) > (passo or 1e-6) / 2 + 1e-6 and cliques < self.MAX_CLIQUES:
            sentido = 1 if destino > v else -1
            n = 1 if not passo else max(1, min(8, round(abs(destino - v) / passo)))
            self._clicar_seta(linha, sentido * inverte, n)
            cliques += n
            texto = self._firme(linha)
            novo = ac._numero(texto)
            if novo is None:
                raise Parou(f"perdi a leitura de {linha.nome}")
            if novo == v:
                parado += 1
                if parado == 2 and passo is None:
                    inverte = -inverte      # nunca respondeu: pode estar na ponta da lista com a seta invertida
                elif parado >= (3 if passo else 4):
                    break       # chegou no limite do jogo, ou o ajuste nao muda
                continue
            parado = 0
            if (novo > v) != (sentido > 0):
                inverte = -inverte
            if passo is None and n == 1:
                passo = abs(novo - v)
            elif abs(novo - v) < (passo or 1e9) * .99:
                passo = abs(novo - v)
            # o passo do jogo nao cai no numero exato: fica no mais perto. Clique para o lado contrario (seta
            # invertida, como na distribuicao de freio e na marcha final) nao conta: volta e segue.
            passou = n == 1 and (destino - v) * (destino - novo) <= 0
            if passou and abs(destino - novo) > abs(destino - v) + 1e-6:
                self._clicar_seta(linha, -sentido * inverte)
                texto = self._firme(linha)
                novo = ac._numero(texto)
                if novo is None:
                    raise Parou(f"perdi a leitura de {linha.nome}")
            v = novo
            if passou:
                break
        self.no_limite = parado > 0
        return antes, texto, destino

    # -------------------------------------------------------- pacote
    def aplicar(self, mudancas, ao_mudar=None):
        """mudancas: [{aba, nome, eixo, destino, esperado}]. Devolve a lista com antes, depois e ok de cada uma."""
        feitas, lados = [], {}
        self._ult = None
        tela = self.ver()
        ordem = {}
        for m in mudancas:
            ordem.setdefault(m["aba"], []).append(m)
        abas = sorted(ordem, key=lambda a: junto(a) != junto(tela.aberta))   # comeca pela aba aberta
        try:
            for aba in abas:
                tela = self.abrir_aba(aba, tela)
                for m in ordem[aba]:
                    linha = self._achar(tela, m)
                    if linha is None or not linha.ativo:
                        feitas.append({**m, "ok": False, "erro": "nao esta liberado neste carro" if linha else "nao achei na tela"})
                        continue
                    par = (aba, junto(m["nome"]), m["eixo"][0]) if m["eixo"] in ("DE", "DD", "TE", "TD") else None
                    if par in lados and ac._iguais(self._firme(linha), lados[par]["depois"]):
                        # configuracao simetrica: mudar um lado ja mudou o outro
                        feitas.append({**lados[par], **m, "antes": lados[par]["antes"], "depois": lados[par]["depois"]})
                        continue
                    try:
                        antes, depois, destino = self.ajustar(linha, m["destino"], m.get("esperado"))
                    except Parou:
                        feitas.append(self._no_meio(linha, m))
                        raise
                    a, d = ac._numero(antes), ac._numero(depois)
                    f = {**m, "antes": antes, "depois": depois, "ok": a != d or abs(d - destino) < 1e-6}
                    if not f["ok"]:
                        f["obs"] = "o valor nao mudou"
                    elif self.no_limite:
                        f["obs"] = "parou no limite do jogo"
                    elif abs(d - destino) > max(1e-6, abs(destino - a) * .34):
                        f["obs"] = f"queria {destino:g}, ficou no mais perto que o jogo tem"
                    if (d - a) * (destino - a) < 0:     # nunca deveria acontecer: conta a verdade
                        f["obs"] = f"ATENCAO: foi para o lado contrario, queria {destino:g}"
                    feitas.append(f)
                    if par:
                        lados[par] = f
                    self.log(f"[acerto] {m['nome']} ({m['eixo']}): {antes} -> {depois} (queria {destino:g})")
                    if ao_mudar:
                        ao_mudar(f)
                tela = self.ver()    # simetrico: um lado pode ter mudado o outro
        except Parou as e:
            e.feitas = feitas
            raise
        return feitas

    def _no_meio(self, linha, m):
        """Parou no meio de um ajuste: conta a verdade sobre onde o valor ficou."""
        time.sleep(0.2)
        antes, depois = self._primeiro, ""
        try:
            if self.jogo_em_foco():
                img, s, _ = self.leitor.base(self.capturar())
                depois = valor_certo(self.leitor.valor_em(img, s, linha.coluna, linha.y), linha.nome)
        except Exception as e:
            self.log(f"[acerto] {type(e).__name__}: {e}")
        if antes and ac._numero(depois) is not None:
            return {**m, "antes": antes, "depois": depois, "ok": True, "obs": "ficou no meio do caminho"}
        return {**m, "ok": False, "erro": "nao sei em que valor ficou, confira na tela"}

    @staticmethod
    def _achar(tela, m):
        iguais = [x for x in tela.linhas if junto(x.nome) == junto(nome_certo(m["nome"])) and x.eixo == m["eixo"]]
        # na suspensao ha Casquilho e amortecedores tambem da 3a mola, na coluna do meio: o eixo ja separa
        return iguais[0] if iguais else None
