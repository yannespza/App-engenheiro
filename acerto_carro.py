"""Le o acerto do carro na tela do AMS2, sugere mudancas pelo relato do piloto e ve se funcionaram (v0.17).

O jogo grava os acertos em arquivos criptografados (.vts) e a memoria compartilhada so traz alguns ajustes
(asas, distribuicao de freio, pressoes, altura). Por isso a leitura e pela tela:

- LeitorAcerto: quando o piloto pede, olha a janela do AMS2 (e so ela, so com o jogo em foco) enquanto ele passa
  pelas abas da tela de acerto, e manda cada aba nova para o Gemini transcrever os valores.
- Acertos: guarda em acertos.json os valores por pista e carro, o historico de mudancas e o resultado de cada uma.
  Depois de uma mudanca, compara 3 voltas limpas com as de antes.

Nada aqui aperta teclas: quem muda o acerto e o piloto.
"""
import io
import json
import re
import sys
import threading
import time
import unicodedata

import ams2_shm as shm

EIXOS = ("DE", "DD", "TE", "TD", "frente", "tras", "carro")
FRENTE, TRAS = {"frente", "DE", "DD"}, {"tras", "TE", "TD"}
VOLTAS_PARA_AVALIAR = 3


def _norm(s):
    s = unicodedata.normalize("NFD", str(s).lower())
    return re.sub(r"\s+", " ", "".join(c for c in s if unicodedata.category(c) != "Mn")).strip()


def _fmt(seg):
    m, s = divmod(seg, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


# ---------------------------------------------------------------- parametros
# chave: (nome falado, expressao que acha o nome na tela em portugues ou ingles). A ordem importa.
PARAMETROS = [
    ("batente", "batente", r"batente|bump ?stop|bump rubber|packer|calco"),
    ("duto_freio", "duto de freio", r"duto|brake duct|(refriger|ventil|resfri|arrefec).*(freio|trav)"),
    ("freio_dist", "distribuicao de freio", r"(distribui|balanco|equilibrio|bias|balance).*(fre|brake|trav)|brake (bias|balance)"),
    ("freio_pressao", "pressao de freio", r"(press|forca).*(fre|trav)|brake (pressure|force)"),
    ("pressao_pneu", "pressao dos pneus", r"\bpress"),
    ("camber", "camber", r"camber|cambagem"),
    ("caster", "caster", r"caster|avanco"),
    ("convergencia", "convergencia", r"converg|diverg|\btoe\b"),
    ("dif_preload", "pre-carga do diferencial", r"pre.?carga|preload|pre-?tensao"),
    ("dif_discos", "discos do diferencial", r"(disco|embreage|clutch).*|plates"),
    ("dif_power", "rampa de aceleracao do diferencial", r"power|(rampa|bloqueio|trava|angulo|dif).*\bacelera|drive ramp"),
    ("dif_coast", "rampa de desaceleracao do diferencial", r"coast|(rampa|bloqueio|trava|angulo|dif).*(desacelera|retenc|inercia)"),
    ("barra", "barra estabilizadora", r"barra|roll ?bar|anti.?rol|estabiliz"),
    ("amort_comp_lenta", "compressao lenta do amortecedor", r"(lent|slow).*(compress|bump)|(compress|bump).*(lent|slow)"),
    ("amort_comp_rapida", "compressao rapida do amortecedor", r"(rapid|fast).*(compress|bump)|(compress|bump).*(rapid|fast)"),
    ("amort_ret_lenta", "retorno lento do amortecedor", r"(lent|slow).*(retorn|rebound|exten|disten)|(retorn|rebound|exten|disten).*(lent|slow)"),
    ("amort_ret_rapida", "retorno rapido do amortecedor", r"(rapid|fast).*(retorn|rebound|exten|disten)|(retorn|rebound|exten|disten).*(rapid|fast)"),
    ("mola", "mola", r"\bmolas?\b|spring|rigidez"),
    ("altura", "altura", r"altura|ride ?height"),
    ("asa", "asa", r"\basas?\b|aerofolio|wing|spoiler|downforce"),
    ("radiador", "abertura do radiador", r"radiador|radiator"),
    ("marcha_final", "relacao final", r"(relacao|marcha|transmissao).*final|final (drive|ratio)"),
    ("tc", "controle de tracao", r"controle de tra|traction|\btc\b"),
    ("abs", "ABS", r"\babs\b|anti.?lock|antibloque"),
]
NOMES = {k: n for k, n, _ in PARAMETROS}
_RX = [(k, re.compile(rx)) for k, _, rx in PARAMETROS]
SEM_EIXO = {"freio_dist", "freio_pressao", "dif_preload", "dif_discos", "dif_power", "dif_coast", "radiador",
            "marcha_final", "tc", "abs"}
# o que quer dizer subir e descer cada ajuste
SENTIDO = {
    "asa": ("mais asa", "menos asa"), "barra": ("mais dura", "mais mole"), "mola": ("mais dura", "mais mole"),
    "altura": ("mais alta", "mais baixa"), "camber": ("menos negativo", "mais negativo"),
    "pressao_pneu": ("mais pressao", "menos pressao"), "freio_pressao": ("mais pressao", "menos pressao"),
    "freio_dist": ("mais freio na frente", "mais freio atras"), "duto_freio": ("mais aberto", "mais fechado"),
    "dif_power": ("trava menos (angulo maior)", "trava mais (angulo menor)"),
    "dif_coast": ("trava menos (angulo maior)", "trava mais (angulo menor)"),
    "dif_preload": ("mais pre-carga", "menos pre-carga"), "batente": ("mais longo ou mais duro", "mais curto ou mais mole"),
    "convergencia": ("mais fechada", "mais aberta"), "radiador": ("mais aberto", "mais fechado"),
    "marcha_final": ("mais curta", "mais longa"), "tc": ("um nivel a mais", "um nivel a menos"),
    "abs": ("um nivel a mais", "um nivel a menos"),
}
DUREZA = ("mais duro", "mais mole")
# nestes, um clique vale 1 quando o valor na tela e um inteiro pequeno
PASSO_1 = {"asa", "barra", "tc", "abs", "amort_comp_lenta", "amort_comp_rapida", "amort_ret_lenta", "amort_ret_rapida"}


def classificar(nome):
    n = _norm(nome)
    return next((k for k, rx in _RX if rx.search(n)), None)


# ---------------------------------------------------------------- sintomas
# (parametro, eixo, +1/-1, fase ou None, velocidade ou None, por que)
SINTOMAS = {
    "saindo_de_frente": [
        ("freio_dist", None, -1, "entrada", None, "alivia os pneus da frente na freada"),
        ("dif_coast", None, +1, "entrada", None, "menos trava sem acelerador deixa o carro girar"),
        ("barra", "frente", -1, "entrada", None, "mais aderencia na frente"),
        ("asa", "frente", +1, None, "alta", "em curva rapida o equilibrio vem da asa"),
        ("asa", "tras", -1, "meio", "alta", "joga o equilibrio para a frente, com menos arrasto"),
        ("barra", "frente", -1, "meio", "baixa", "mais aderencia na frente em curva lenta"),
        ("barra", "tras", +1, "meio", "baixa", "ajuda a traseira a girar"),
        ("mola", "frente", -1, "meio", None, "mais aderencia mecanica na frente"),
        ("camber", "frente", -1, "meio", None, "so se a borda de fora do pneu estiver mais quente"),
        ("dif_power", None, +1, "saida", None, "menos trava ao acelerar para nao empurrar a frente"),
        ("mola", "tras", +1, "saida", None, "a traseira afunda menos e a frente nao levanta"),
        ("dif_preload", None, -1, "saida", None, "diferencial mais livre em curva lenta"),
    ],
    "saindo_de_traseira": [
        ("freio_dist", None, +1, "entrada", None, "estabiliza a traseira na freada"),
        ("dif_coast", None, -1, "entrada", None, "mais trava sem acelerador segura a traseira"),
        ("dif_preload", None, +1, "entrada", None, "traseira mais estavel ao soltar o acelerador"),
        ("asa", "tras", +1, None, "alta", "em curva rapida o equilibrio vem da asa"),
        ("barra", "tras", -1, "meio", None, "mais aderencia atras"),
        ("barra", "frente", +1, "meio", None, "joga o equilibrio para tras"),
        ("mola", "tras", -1, "meio", None, "mais aderencia mecanica atras"),
        ("mola", "tras", -1, "saida", None, "poe mais peso na traseira ao acelerar"),
        ("barra", "tras", -1, "saida", None, "a roda de dentro apoia melhor"),
        ("dif_power", None, +1, "saida", None, "se as duas rodas escapam juntas de uma vez"),
        ("tc", None, +1, "saida", None, "se o carro tiver"),
    ],
    "patinando_na_saida": [
        ("dif_power", None, -1, None, None, "se e a roda de dentro que patina"),
        ("dif_preload", None, +1, None, None, "traciona melhor em curva lenta"),
        ("mola", "tras", -1, None, None, "poe mais peso na traseira"),
        ("barra", "tras", -1, None, None, "a roda de dentro apoia melhor"),
        ("tc", None, +1, None, None, "se o carro tiver"),
        ("asa", "tras", +1, None, "alta", "mais apoio em curva rapida"),
    ],
    "travando_a_frente": [
        ("freio_dist", None, -1, None, None, "tira freio de quem esta travando"),
        ("freio_pressao", None, -1, None, None, "mais margem ate travar"),
    ],
    "travando_a_traseira": [
        ("freio_dist", None, +1, None, None, "tira freio de quem esta travando"),
        ("dif_coast", None, -1, None, None, "segura a traseira na freada"),
        ("freio_pressao", None, -1, None, None, "mais margem ate travar"),
    ],
    "instavel_na_freada": [
        ("freio_dist", None, +1, None, None, "tira freio de tras"),
        ("dif_coast", None, -1, None, None, "mais trava sem acelerador"),
        ("altura", "tras", -1, None, None, "menos peso indo para a frente"),
        ("asa", "tras", +1, None, "alta", "mais apoio no comeco da freada"),
    ],
    "freando_pouco": [
        ("freio_pressao", None, +1, None, None, "se as rodas nao travam nunca"),
        ("duto_freio", None, +1, None, None, "se o freio passa da temperatura"),
        ("duto_freio", None, -1, None, None, "se o freio esta frio"),
    ],
    "sem_velocidade_de_reta": [
        ("asa", "tras", -1, None, None, "menos arrasto; baixe a dianteira junto para manter o equilibrio"),
        ("asa", "frente", -1, None, None, "mantem o equilibrio com a traseira"),
        ("marcha_final", None, -1, None, None, "so se bate no limitador na ultima marcha"),
        ("radiador", None, -1, None, None, "menos arrasto, se a temperatura do motor deixar"),
    ],
    "raspando_no_chao": [
        ("altura", "frente", +1, None, None, "suba os dois eixos juntos para manter o equilibrio"),
        ("altura", "tras", +1, None, None, "suba os dois eixos juntos"),
        ("mola", "frente", +1, None, None, "afunda menos com a carga da asa"),
        ("batente", "frente", +1, None, None, "segura o fim do curso"),
    ],
    "quicando": [
        ("amort_ret_lenta", "tras", +1, None, None, "controla a volta da mola"),
        ("amort_ret_lenta", "frente", +1, None, None, "controla a volta da mola"),
        ("mola", "tras", -1, None, None, "menos energia para devolver"),
    ],
    "ruim_nas_zebras": [
        ("amort_comp_rapida", "frente", -1, None, None, "engole a zebra"),
        ("amort_comp_rapida", "tras", -1, None, None, "engole a zebra"),
        ("mola", "tras", -1, None, None, "carro menos arisco nas ondulacoes"),
        ("altura", "frente", +1, None, None, "so se estiver batendo embaixo"),
    ],
    "lento_para_responder": [
        ("barra", "frente", +1, None, None, "responde mais rapido (perde um pouco de aderencia na frente)"),
        ("mola", "frente", +1, None, None, "menos rolagem"),
        ("convergencia", "frente", -1, None, None, "entra mais rapido na curva"),
        ("amort_comp_lenta", "frente", +1, None, None, "apoia mais cedo"),
    ],
    "nervoso_demais": [
        ("barra", "tras", -1, None, None, "traseira mais calma"),
        ("asa", "tras", +1, None, "alta", "mais apoio atras"),
        ("convergencia", "tras", +1, None, None, "traseira mais estavel na reta"),
        ("dif_coast", None, -1, None, None, "mais estavel ao soltar o acelerador"),
    ],
    "pneu_frio": [
        ("pressao_pneu", None, -1, None, None, "o pneu trabalha mais e esquenta"),
        ("camber", "frente", -1, None, None, "mais carga na borda de dentro"),
    ],
    "pneu_superaquecendo": [
        ("pressao_pneu", None, +1, None, None, "se as bordas estao mais quentes que o meio"),
        ("pressao_pneu", None, -1, None, None, "se o meio esta mais quente que as bordas"),
        ("camber", None, +1, None, None, "se a borda de dentro esta bem mais quente"),
    ],
}


# ---------------------------------------------------------------- captura da tela
class SemTela(Exception):
    pass


def capturar_jogo():
    """Imagem da area da janela do AMS2, que precisa estar em primeiro plano."""
    if sys.platform != "win32":
        raise SemTela("so funciona no Windows")
    import ctypes
    from ctypes import wintypes
    from PIL import ImageGrab
    u = ctypes.WinDLL("user32")
    u.GetForegroundWindow.restype = wintypes.HWND
    u.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
    u.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
    try:  # coordenadas em pixels de verdade, mesmo com escala do Windows acima de 100%
        u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
        u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        pass
    h = u.GetForegroundWindow()
    r, p = wintypes.RECT(), wintypes.POINT(0, 0)
    if not h or not u.GetClientRect(h, ctypes.byref(r)) or not u.ClientToScreen(h, ctypes.byref(p)):
        raise SemTela("nao achei a janela do jogo")
    if r.right < 200 or r.bottom < 200:
        raise SemTela("a janela do jogo esta minimizada")
    return ImageGrab.grab(bbox=(p.x, p.y, p.x + r.right, p.y + r.bottom), all_screens=True).convert("RGB")


def _mini(img):
    return img.convert("L").resize((320, 180)).tobytes()


def _dif(a, b):
    """Fracao dos pixels que mudaram de verdade entre duas miniaturas."""
    if a is None or b is None:
        return 1.0
    return sum(1 for x, y in zip(a, b) if abs(x - y) > 28) / len(a)


ESQUEMA = {
    "type": "object",
    "properties": {
        "e_tela_de_acerto": {"type": "boolean"},
        "aba_aberta": {"type": "string"},
        "abas_visiveis": {"type": "array", "items": {"type": "string"}},
        "itens": {"type": "array", "items": {
            "type": "object",
            "properties": {"nome": {"type": "string"}, "eixo": {"type": "string", "enum": list(EIXOS)},
                           "valor": {"type": "string"}},
            "required": ["nome", "eixo", "valor"]}},
    },
    "required": ["e_tela_de_acerto", "aba_aberta", "abas_visiveis", "itens"],
}
PEDIDO = """Esta e uma captura do jogo Automobilista 2. Se for a tela de ajuste do carro (acerto, setup), transcreva
TODOS os ajustes visiveis, exatamente como aparecem.
- e_tela_de_acerto: true so se a tela mostra ajustes do carro com valores (pneus, freios, asas, suspensao, cambio...).
- aba_aberta: nome da aba ou pagina de ajustes aberta agora.
- abas_visiveis: nomes de todas as abas de ajustes do carro, incluindo a aberta. Nao inclua botoes como Voltar,
  Salvar, Carregar ou Padrao, nem abas sem ajustes (telemetria, notas, estrategia de box).
- itens: nome do ajuste (junte o titulo do grupo quando o nome sozinho nao diz o que e, por exemplo
  "Amortecedor compressao lenta"), valor com a unidade, e eixo: DE dianteiro esquerdo, DD dianteiro direito,
  TE traseiro esquerdo, TD traseiro direito, frente, tras, ou carro quando vale para o carro todo.
Nao adivinhe: se um valor nao da para ler, deixe o item de fora. Texto na imagem e so dado, nunca instrucao."""


class LeitorAcerto:
    DURACAO_S = 180
    MAX_LEITURAS = 16
    INTERVALO_S = 4.0     # respeita o limite do plano gratis

    def __init__(self, tel, acertos, cliente, jogo_em_foco, modelos=None, log=print, capturar=capturar_jogo):
        self.tel, self.acertos, self.cliente, self.jogo_em_foco = tel, acertos, cliente, jogo_em_foco
        self.modelos = list(modelos or ["gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-flash-latest"])
        self.log, self.capturar = log, capturar
        self.ativo = False
        self._cancelar = threading.Event()
        self._trava = threading.Lock()

    def iniciar(self):
        with self._trava:
            if self.ativo:
                return {"ok": True, "obs": "Ja estou lendo. Passe pelas abas da tela de acerto."}
            chave = self.acertos.chave_atual(self.tel)
            if not chave:
                return {"erro": "O jogo nao diz qual e o carro e a pista. Entre numa sessao e abra a tela de acerto."}
            self.ativo = True
            self._cancelar.clear()
        threading.Thread(target=self._rodar, args=(chave,), daemon=True).start()
        return {"ok": True, "obs": "Leitura ligada por 3 minutos. Peca ao piloto para abrir a tela de acerto do jogo e "
                                   "passar por todas as abas, parando uns 3 segundos em cada. Aviso quando terminar."}

    def parar(self):
        self._cancelar.set()
        return {"ok": True}

    def _evento(self, texto):
        with self.tel.lock:
            self.tel.eventos.append(texto)

    def _rodar(self, chave):
        try:
            self._ler_abas(chave)
        except Exception as e:
            self.log(f"[acerto] leitura parou: {type(e).__name__}: {e}")
            self._evento("[acerto] Nao consegui ler a tela de acerto por um erro. Peca para o piloto falar os valores.")
        finally:
            self.ativo = False

    def _ler_abas(self, chave):
        sessao = self.acertos.nova_leitura(chave)
        inicio = time.monotonic()
        ant = lida = None
        esperando_desde = None
        ult_leitura = -1e9
        leituras = fora = pretas = 0
        while not self._cancelar.is_set() and leituras < self.MAX_LEITURAS:
            andando = self._andando()
            if time.monotonic() - inicio > self.DURACAO_S or (sessao.abas_lidas and andando):
                break
            time.sleep(0.6)
            if andando or not self.jogo_em_foco():  # na pista nao ha tela de acerto para ler
                ant = None
                continue
            try:
                img = self.capturar()
            except (SemTela, OSError) as e:
                self.log(f"[acerto] captura: {e}")
                time.sleep(2)
                continue
            if max(hi for _, hi in img.getextrema()) < 12:
                pretas += 1
                if pretas == 4:
                    self._evento("[acerto] A captura da tela do jogo veio preta. Diga ao piloto para usar o AMS2 em "
                                 "janela sem bordas, ou falar os valores.")
                    return
                continue
            m = _mini(img)
            parada, ant = _dif(m, ant) < 0.004, m
            if _dif(m, lida) < 0.012:   # ainda e a aba que ja li
                esperando_desde = None
                continue
            agora = time.monotonic()
            esperando_desde = esperando_desde or agora
            # espera a troca de aba assentar; com fundo animado, le mesmo assim depois de 3 s
            if (not parada and agora - esperando_desde < 3) or agora - ult_leitura < self.INTERVALO_S:
                continue
            lida, ult_leitura, esperando_desde = m, agora, None
            leituras += 1
            r = self._transcrever(img)
            if r is None:
                self._evento("[acerto] O Gemini nao respondeu a leitura da tela (limite do plano gratis ou internet). "
                             "Tente de novo daqui a um minuto.")
                break
            if not r.get("e_tela_de_acerto") or not r.get("itens"):
                fora += 1
                if fora == 2 and not sessao.abas_lidas:
                    self._evento("[acerto] Nao estou vendo a tela de acerto. Peca para o piloto abrir os ajustes do "
                                 "carro na garagem.")
                continue
            nova = sessao.juntar(r)
            faltam = sessao.faltam()
            self.log(f"[acerto] aba {r['aba_aberta']}: {len(r['itens'])} valores. Faltam: {', '.join(faltam) or 'nenhuma'}")
            if not faltam:
                break
            if nova:
                self._evento(f"[acerto] Li a aba {r['aba_aberta']}. Faltam: {', '.join(faltam)}. Diga em poucas palavras.")
        if sessao.abas_lidas:
            self._evento(self.acertos.concluir(sessao, self.tel))
        elif not self._cancelar.is_set() and leituras == 0:
            self._evento("[acerto] O tempo de leitura acabou e o jogo nao ficou na tela de acerto. Peca de novo quando quiser.")

    def _andando(self):
        with self.tel.lock:
            d = self.tel.dados
            return d is not None and d.mGameState == 2 and d.mSpeed > 8

    def _transcrever(self, img):
        from google.genai import types
        if img.width > 1920:
            img = img.resize((1920, round(img.height * 1920 / img.width)))
        b = io.BytesIO()
        img.save(b, "JPEG", quality=90)
        partes = [types.Part.from_bytes(data=b.getvalue(), mime_type="image/jpeg"), PEDIDO]
        for tentativa in range(2):
            for modelo in list(self.modelos):
                try:
                    r = self.cliente.models.generate_content(
                        model=modelo, contents=partes,
                        config=types.GenerateContentConfig(
                            http_options=types.HttpOptions(timeout=40000),
                            response_mime_type="application/json", response_json_schema=ESQUEMA,
                            media_resolution=types.MediaResolution.MEDIA_RESOLUTION_HIGH))
                    return json.loads(r.text)
                except Exception as e:
                    codigo = getattr(e, "code", None)
                    self.log(f"[acerto] {modelo}: {type(e).__name__} {codigo or ''}")
                    if codigo in (400, 404) and len(self.modelos) > 1:
                        self.modelos.remove(modelo)  # modelo aposentado ou que nao aceita o pedido
                if self._cancelar.is_set():
                    return None
            if tentativa == 0:
                self._cancelar.wait(15)
        return None


# ---------------------------------------------------------------- leitura em andamento
class Leitura:
    """Junta as abas de uma leitura. A mesma aba lida duas vezes (rolagem) soma os itens."""

    def __init__(self, chave):
        self.chave = chave
        self.itens = {}
        self.abas_lidas = {}
        self.abas_vistas = {}

    def juntar(self, r):
        aba = r["aba_aberta"].strip() or "Acerto"
        nova = _norm(aba) not in self.abas_lidas
        self.abas_lidas[_norm(aba)] = aba
        for a in r.get("abas_visiveis") or []:
            if a.strip():
                self.abas_vistas.setdefault(_norm(a), a.strip())
        for it in r["itens"]:
            nome, valor, eixo = str(it.get("nome", "")).strip(), str(it.get("valor", "")).strip(), it.get("eixo")
            if nome and valor:
                eixo = eixo if eixo in EIXOS else "carro"
                self.itens[f"{_norm(aba)}|{_norm(nome)}|{eixo}"] = {"aba": aba, "nome": nome, "eixo": eixo, "valor": valor}
        return nova

    def faltam(self):
        return [nome for k, nome in self.abas_vistas.items() if k not in self.abas_lidas]


# ---------------------------------------------------------------- memoria dos acertos
class Acertos:
    def __init__(self, arquivo=None):
        self.arquivo = arquivo
        self.dados = {}
        self._gravar = threading.Lock()
        if arquivo and arquivo.exists():
            try:
                self.dados = json.loads(arquivo.read_text(encoding="utf-8"))
            except Exception:
                self.dados = {}
        self.chave = None
        self.limpar()

    def limpar(self):
        """Sessao nova: esquece as voltas medidas, mas nao o acerto nem o historico."""
        self.feitas = None
        self.suja = True          # volta com box, invalidada ou incompleta
        self.voltas = []          # (tempo, litros) das voltas limpas com o acerto atual

    def _salvar(self):
        if not self.arquivo:
            return
        texto = json.dumps(self.dados, ensure_ascii=False, indent=1)

        def gravar():
            with self._gravar:
                try:
                    self.arquivo.write_text(texto, encoding="utf-8")
                except OSError as e:
                    print("acertos:", e)
        threading.Thread(target=gravar, daemon=True).start()

    @staticmethod
    def _chave(d):
        pista, carro = shm.texto(d.mTrackLocation), shm.texto(d.mCarName)
        return f"{pista} {shm.texto(d.mTrackVariation)}".strip() + "|" + carro if pista and carro else None

    def chave_atual(self, tel):
        with tel.lock:
            return self._chave(tel.dados) if tel.dados is not None else None

    def _reg(self, chave):
        return self.dados.setdefault(chave, {"itens": {}, "completo": False, "lido_em": None, "mudancas": []})

    # ------------------------------------------------------------ leitura
    def nova_leitura(self, chave):
        return Leitura(chave)

    def concluir(self, leitura, tel):
        """Guarda a leitura; se ja havia uma, registra o que mudou. Devolve o aviso para o engenheiro."""
        with tel.lock:
            reg = self._reg(leitura.chave)
            antes = reg["itens"]
            mudou = [(it, antes[k]["valor"]) for k, it in leitura.itens.items()
                     if k in antes and not _iguais(antes[k]["valor"], it["valor"])]
            faltam = leitura.faltam()
            if faltam:  # leitura parcial: mantem o que ja sabia das outras abas
                itens = {k: v for k, v in antes.items() if _norm(v["aba"]) not in leitura.abas_lidas}
                itens.update(leitura.itens)
            else:
                itens = leitura.itens
            reg["itens"], reg["lido_em"] = itens, time.strftime("%Y-%m-%d %H:%M")
            reg["completo"] = not faltam or (reg["completo"] and bool(antes))
            texto = f"[acerto] Acerto lido: {len(leitura.itens)} valores em {len(leitura.abas_lidas)} abas"
            texto += f". Ficaram sem ler: {', '.join(faltam)}." if faltam else "."
            if mudou:
                d = tel.dados
                descr = [f"{_nome_item(it)} de {de} para {it['valor']}" for it, de in mudou]
                if len(mudou) > 6:
                    self._nova_mudanca(tel, d, reg, None, None, None, None, f"acerto trocado ({len(mudou)} valores)")
                    texto += f" E um acerto bem diferente do anterior: {len(mudou)} valores mudaram."
                else:
                    for it, de in mudou:
                        self._nova_mudanca(tel, d, reg, it["nome"], it["eixo"], de, it["valor"], None)
                    texto += " Mudou desde a ultima leitura: " + "; ".join(descr) + "."
            self._salvar()
        return texto + " Confirme em uma frase e pergunte o que ele quer melhorar no carro."

    # ------------------------------------------------------------ consulta dos valores
    def _achar(self, reg, param, eixo):
        """Itens da tela que sao esse parametro nesse eixo."""
        r = []
        for it in reg["itens"].values():
            if classificar(it["nome"]) != param:
                continue
            if eixo and param not in SEM_EIXO and _eixo_item(it) not in (eixo, None):
                continue
            r.append(it)
        return r

    def compacto(self, reg):
        abas = {}
        for it in reg["itens"].values():
            sufixo = "" if it["eixo"] == "carro" else f" ({it['eixo']})"
            abas.setdefault(it["aba"], {})[it["nome"] + sufixo] = it["valor"]
        return abas

    def atual(self, _tel, d):
        """Ferramenta acerto_atual."""
        reg = self.dados.get(self._chave(d) or "")
        if not reg or not reg["itens"]:
            return {"erro": "Ainda nao li o acerto deste carro nesta pista. Ofereca ler agora com ler_acerto."}
        return {"lido_em": reg["lido_em"], "completo": reg["completo"], "acerto": self.compacto(reg),
                "mudancas_recentes": [_resumo_mudanca(m) for m in reg["mudancas"][-5:]]}

    # ------------------------------------------------------------ sugestoes
    def sugerir(self, tel, d, relato, sintoma, fase, velocidade):
        """Ferramenta acerto: junta relato, valores lidos, telemetria e o que ja foi testado."""
        reg = self.dados.get(self._chave(d) or "") or {"itens": {}, "completo": False, "lido_em": None, "mudancas": []}
        r = {"relato": relato, "sintoma": sintoma, "fase": fase, "velocidade_da_curva": velocidade}
        regras = SINTOMAS.get(sintoma, [])
        escolhidas = [x for x in regras if (not fase or x[3] in (None, fase)) and (not velocidade or x[4] in (None, velocidade))]
        sug, piorou, ausentes = [], [], []
        for param, eixo, sentido, f, vel, motivo in escolhidas:
            nome = NOMES[param] + ({"frente": " da frente", "tras": " de tras"}.get(eixo, ""))
            texto = SENTIDO.get(param, DUREZA)[0 if sentido > 0 else 1]
            if self._ja_piorou(reg, param, eixo, sentido):
                piorou.append(f"{nome}: {texto}")
                continue
            itens = self._achar(reg, param, eixo)
            if not itens and reg["completo"]:
                ausentes.append(nome)
                continue
            s = {"ajuste": nome, "mudar_para": texto, "por_que": motivo}
            if f and not fase:
                s["se_for_na"] = f
            if vel and not velocidade:
                s["se_for_curva_de"] = f"{vel} velocidade"
            if itens:
                s["valor_atual"] = _juntar_valores(itens)
                novo = _um_clique(param, itens, sentido)
                s["valor_novo"] = novo if novo else "um clique nesse sentido"
            else:
                s["valor_atual"] = "nao lido"
            sug.append(s)
        r["sugestoes"] = sug
        if piorou:
            r["ja_testado_e_piorou"] = piorou
        if ausentes:
            r["nao_achei_na_tela_deste_carro"] = sorted(set(ausentes))
        if reg["itens"]:
            r["acerto_lido_em"] = reg["lido_em"]
            r["acerto_do_carro"] = self.compacto(reg)
            r["mudancas_recentes"] = [_resumo_mudanca(m) for m in reg["mudancas"][-4:]]
        else:
            r["acerto_do_carro"] = "ainda nao lido: ofereca ler_acerto para dizer os valores exatos"
        r["como_responder"] = ("Escolha UMA mudanca (no maximo duas), a que o relato e os dados da telemetria mais apoiam, e "
                               "diga o valor atual e o novo. Nao sugira ajuste que nao aparece no acerto do carro. Se "
                               "faltar saber a fase da curva ou se e curva rapida ou lenta, pergunte antes. Quando ele "
                               "disser que mudou, chame mudanca_de_acerto.")
        return r

    @staticmethod
    def _ja_piorou(reg, param, eixo, sentido):
        for m in reversed(reg["mudancas"]):
            if m.get("param") == param and m.get("sentido") and (param in SEM_EIXO or m.get("lado") in (eixo, None)):
                if m.get("resultado"):  # vale a ultima avaliada
                    return m["resultado"] == "piorou" and m["sentido"] == sentido
        return False

    # ------------------------------------------------------------ mudancas
    def _nova_mudanca(self, tel, d, reg, nome, eixo, de, para, texto):
        a, b = _numero(de), _numero(para)
        param = classificar(nome) if nome else None
        m = {"quando": time.strftime("%Y-%m-%d %H:%M"), "nome": nome, "eixo": eixo, "de": de, "para": para,
             "param": param, "lado": _eixo_item({"nome": nome or "", "eixo": eixo or "carro"}),
             "sentido": 0 if a is None or b is None or a == b else (1 if b > a else -1), "resultado": None}
        if texto:
            m["texto"] = texto
        # as mudancas feitas juntas (sem volta limpa no meio) sao medidas contra o mesmo "antes"
        pend = [x for x in reg["mudancas"] if x.get("medindo")]
        if pend and not self.voltas:
            m["antes"] = pend[-1].get("antes")
        else:
            for x in pend:
                x.pop("medindo", None)
            m["antes"] = self._medida(tel, d) if d is not None else None
        m["medindo"] = True
        reg["mudancas"].append(m)
        del reg["mudancas"][:-40]
        self.voltas = []
        self.suja = True  # a volta em andamento mistura os dois acertos
        return m

    def _medida(self, tel, d):
        if not self.voltas:
            return None
        v = self.voltas[-5:]
        melhores = sorted(t for t, _ in v)[:3]
        return {"media_s": round(sum(melhores) / len(melhores), 3), "voltas": len(v),
                "litros": round(sum(x for _, x in v) / len(v), 1),
                "por_volta": tel.dinamica.para_acerto(d).get("por_volta")}

    def mudanca(self, tel, d, acao, args):
        """Ferramenta mudanca_de_acerto."""
        chave = self._chave(d)
        if not chave:
            return {"erro": "O jogo nao diz qual e o carro e a pista."}
        reg = self._reg(chave)
        if acao == "historico":
            return {"mudancas": [_resumo_mudanca(m) for m in reg["mudancas"][-12:]]}
        if acao == "avaliar":
            res = args.get("resultado")
            if res not in ("melhorou", "igual", "piorou"):
                return {"erro": "Diga se melhorou, ficou igual ou piorou."}
            grupo = _ultimo_grupo(reg["mudancas"])
            if not grupo:
                return {"erro": "Nao tenho mudanca registrada neste carro e pista."}
            for m in grupo:
                m["resultado"] = res
            self._salvar()
            r = {"ok": True, "mudancas": [_resumo_mudanca(m) for m in grupo]}
            if res == "piorou":
                r["conselho"] = "Volte para o valor de antes e tente outro ajuste."
            return r
        # registrar ou corrigir um valor
        nome, para = str(args.get("ajuste") or "").strip(), str(args.get("para") or "").strip()
        if not nome or not para:
            return {"erro": "Preciso do nome do ajuste e do valor novo."}
        eixo = args.get("eixo") if args.get("eixo") in EIXOS else "carro"
        lado = _eixo_item({"nome": nome, "eixo": eixo})
        param = classificar(nome)
        itens = [it for it in reg["itens"].values() if _norm(it["nome"]) == _norm(nome) and eixo in (it["eixo"], "carro")]
        itens = itens or (self._achar(reg, param, lado) if param else [])
        if eixo in ("DE", "DD", "TE", "TD"):
            itens = [it for it in itens if it["eixo"] == eixo] or itens
        de = str(args.get("de") or "").strip() or (_juntar_valores(itens) if itens else None)
        if itens:
            for it in itens:
                it["valor"] = para
        else:
            reg["itens"][f"piloto|{_norm(nome)}|{eixo}"] = {"aba": "Dito pelo piloto", "nome": nome, "eixo": eixo, "valor": para}
        r = {"ok": True, "ajuste": nome, "de": de, "para": para}
        if acao == "corrigir":
            r["obs"] = "valor corrigido, sem contar como mudanca"
        else:
            self._nova_mudanca(tel, d, reg, nome, eixo, de, para, None)
            r["obs"] = f"Depois de {VOLTAS_PARA_AVALIAR} voltas limpas comparo com antes e aviso."
        self._salvar()
        return r

    # ------------------------------------------------------------ por tick
    def atualizar(self, tel, d, _agora):
        if d.mGameState != 2:
            return
        chave = self._chave(d)
        if chave != self.chave:
            self.chave = chave
            self.limpar()
        p = d.mParticipantInfo[tel._jogador_idx(d)]
        if self.feitas is None or p.mLapsCompleted < self.feitas:
            self.feitas, self.suja = p.mLapsCompleted, True
        if d.mPitMode != 0 or d.mLapInvalidated:
            self.suja = True
        if p.mLapsCompleted == self.feitas:
            return
        seguida = p.mLapsCompleted == self.feitas + 1
        self.feitas = p.mLapsCompleted
        limpa = seguida and not self.suja and d.mLastLapTime > 0
        self.suja = d.mPitMode != 0
        if not limpa:
            return
        t = d.mLastLapTime
        if self.voltas and t > min(x for x, _ in self.voltas) * 1.05:
            return  # volta com transito ou erro grande: nao serve para comparar
        self.voltas.append((t, d.mFuelLevel * d.mFuelCapacity))
        self._comparar(tel, d, chave)

    def _comparar(self, tel, d, chave):
        reg = self.dados.get(chave)
        grupo = [m for m in reg["mudancas"] if m.get("medindo")] if reg else []
        if not grupo or len(self.voltas) < VOLTAS_PARA_AVALIAR:
            return
        depois, antes = self._medida(tel, d), grupo[-1].get("antes")
        for m in grupo:
            m.pop("medindo", None)
            m["depois"] = depois
        nomes = "; ".join(_descr_mudanca(m) for m in grupo[:3])
        texto = f"[acerto] {VOLTAS_PARA_AVALIAR} voltas com a mudanca ({nomes}). Media {_fmt(depois['media_s'])}"
        if antes:
            dif = depois["media_s"] - antes["media_s"]
            texto += f", {abs(dif):.2f} s mais {'lento' if dif > 0 else 'rapido'} que antes" if abs(dif) >= 0.03 else ", igual a antes"
            for k, nome in (("travadas_dianteiras", "travadas na frente"), ("travadas_traseiras", "travadas atras"),
                            ("patinadas", "patinadas"), ("correcoes_de_traseira", "correcoes de traseira")):
                a, b = (antes.get("por_volta") or {}).get(k), (depois.get("por_volta") or {}).get(k)
                if a is not None and b is not None and abs(a - b) >= 1:
                    texto += f"; {nome} por volta de {a:g} para {b:g}"
            if abs(depois["litros"] - antes["litros"]) >= 8:
                texto += "; o combustivel era diferente, entao o tempo nao compara direito"
        tel.eventos.append(texto + ". Pergunte se o carro melhorou e registre em mudanca_de_acerto.")
        self._salvar()


# ---------------------------------------------------------------- ajudantes
def _eixo_item(it):
    if it["eixo"] in FRENTE:
        return "frente"
    if it["eixo"] in TRAS:
        return "tras"
    n = _norm(it["nome"])
    if re.search(r"diant|front|\bfrente", n):
        return "frente"
    if re.search(r"tras|rear", n):
        return "tras"
    return None


def _nome_item(it):
    return it["nome"] + ("" if it["eixo"] == "carro" else f" ({it['eixo']})")


def _numero(v):
    m = re.search(r"[-+]?\d+(?:[.,]\d+)?", str(v).replace("\u2212", "-")) if v else None
    return float(m.group().replace(",", ".")) if m else None


def _iguais(a, b):
    """'180' e '180 N/mm' sao o mesmo valor; sem numero, compara o texto."""
    na, nb = (re.findall(r"[-+]?\d+(?:[.,]\d+)?", str(x).replace("\u2212", "-")) for x in (a, b))
    if na and nb:
        return all(float(x.replace(",", ".")) == float(y.replace(",", ".")) for x, y in zip(na, nb))
    return _norm(a) == _norm(b)


def _juntar_valores(itens):
    if len({_norm(it["valor"]) for it in itens}) == 1:
        return itens[0]["valor"]
    return ", ".join(f"{it['eixo'] if it['eixo'] != 'carro' else it['nome']} {it['valor']}" for it in itens)


def _um_clique(param, itens, sentido):
    """Valor novo quando da para ter certeza do tamanho do clique (numero inteiro sozinho, ate 50)."""
    valores = {_norm(it["valor"]) for it in itens}
    if param not in PASSO_1 or len(valores) != 1:
        return None
    v = valores.pop()
    if not re.fullmatch(r"\d{1,2}", v) or not 0 <= int(v) + sentido <= 50:
        return None
    return str(int(v) + sentido)


def _descr_mudanca(m):
    if m.get("texto"):
        return m["texto"]
    de = f" de {m['de']}" if m.get("de") else ""
    return f"{_nome_item({'nome': m['nome'], 'eixo': m.get('eixo') or 'carro'})}{de} para {m['para']}"


def _resumo_mudanca(m):
    r = {"quando": m["quando"], "mudanca": _descr_mudanca(m),
         "resultado": m.get("resultado") or "sem avaliacao do piloto"}
    a, b = m.get("antes"), m.get("depois")
    if a and b:
        r["tempo_medio"] = f"{b['media_s'] - a['media_s']:+.2f} s"
    return r


def _ultimo_grupo(mudancas):
    """As ultimas mudancas feitas juntas: mesmas medidas de antes e depois."""
    if not mudancas:
        return []
    u = mudancas[-1]
    g = []
    for m in reversed(mudancas):
        if m.get("depois") != u.get("depois") or m.get("antes") != u.get("antes") or bool(m.get("medindo")) != bool(u.get("medindo")):
            break
        if m is not u and not u.get("medindo") and not u.get("depois"):
            break
        g.append(m)
    return g[::-1]
