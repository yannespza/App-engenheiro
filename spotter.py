"""Spotter (carro do lado, bandeiras) e frases gravadas para resposta imediata.

As frases sao geradas uma vez com a voz pt-BR do Windows (System.Speech) e ficam em
%APPDATA%/AMS2 Engenheiro/frases. Tocar um .wav pronto e instantaneo; a voz do Gemini
demora ~1 s, o que nao serve para "carro a esquerda".

A conta de lado e a mesma do CrewChief para pCARS2/AMS2: gira as posicoes para o
referencial do carro usando mOrientation[1].
"""
import math
import subprocess
import sys
import threading
import time
import wave
from pathlib import Path

FRASES = {
    "esquerda": "Carro à esquerda.",
    "direita": "Carro à direita.",
    "tres_meio": "Três lado a lado, você no meio.",
    "tres_esq": "Dois carros à esquerda.",
    "tres_dir": "Dois carros à direita.",
    "livre": "Livre.",
    "amarela": "Bandeira amarela.",
    "amarela_dupla": "Amarela dupla, cuidado.",
    "azul": "Bandeira azul, deixa passar.",
    "verde": "Verde, pista livre.",
    "box_ok": "Box, box. Confirmado.",
    "box_ja": "Box já está pedido.",
    "quieto": "Ok, fico quieto.",
    "falar": "Beleza, volto a falar.",
    "nada_repetir": "Não tenho nada pra repetir.",
}

COMPRIMENTO = 5.0      # m (CrewChief usa ~5 para AMS2)
LARGURA = 1.8          # m
ZONA = 6.0             # m de cada lado
FOLGA_LIVRE = 1.0      # m a mais antes de dizer "livre"


def gerar_frases(pasta: Path, log=print):
    """Cria os .wav que faltam usando a voz do Windows. Roda uma vez."""
    pasta.mkdir(parents=True, exist_ok=True)
    faltam = {k: v for k, v in FRASES.items() if not (pasta / f"{k}.wav").exists()}
    if not faltam or sys.platform != "win32":
        return
    linhas = [
        "Add-Type -AssemblyName System.Speech",
        "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer",
        "$v = $s.GetInstalledVoices() | Where-Object { $_.VoiceInfo.Culture.Name -eq 'pt-BR' } | Select-Object -First 1",
        "if ($v) { $s.SelectVoice($v.VoiceInfo.Name) }",
        "$s.Rate = 2",
    ]
    for k, texto in faltam.items():
        arq = str(pasta / f"{k}.wav").replace("'", "''")
        linhas.append(f"$s.SetOutputToWaveFile('{arq}'); $s.Speak('{texto}')")
    linhas.append("$s.SetOutputToNull()")
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", "; ".join(linhas)],
                       timeout=60, creationflags=0x08000000, check=False)  # CREATE_NO_WINDOW
        log(f"Frases do spotter prontas ({len(faltam)}).")
    except Exception as e:  # noqa: BLE001
        log(f"Nao consegui gerar as frases do spotter: {e}")


class Frases:
    """Toca as frases gravadas sem esperar a IA."""

    def __init__(self, pasta: Path):
        self.pasta = pasta
        self.cache = {}
        self._lock = threading.Lock()
        self.ultima = 0.0

    def _carregar(self, chave):
        if chave not in self.cache:
            arq = self.pasta / f"{chave}.wav"
            if not arq.exists():
                return None
            with wave.open(str(arq), "rb") as w:
                self.cache[chave] = (w.readframes(w.getnframes()), w.getframerate(), w.getnchannels())
        return self.cache[chave]

    def tocar(self, chave):
        """Toca em segundo plano; uma frase nova corta a anterior."""
        dados = self._carregar(chave)
        if not dados:
            return False
        with self._lock:
            self._geracao = getattr(self, "_geracao", 0) + 1
            minha = self._geracao
            self.ultima = time.monotonic()
        threading.Thread(target=self._tocar, args=(dados, minha), daemon=True).start()
        return True

    def _tocar(self, dados, minha):
        import sounddevice as sd
        quadros, taxa, canais = dados
        passo = 2048 * 2 * canais
        try:
            with sd.RawOutputStream(samplerate=taxa, channels=canais, dtype="int16") as st:
                for k in range(0, len(quadros), passo):
                    if self._geracao != minha:
                        return
                    st.write(quadros[k:k + passo])
        except Exception as e:  # noqa: BLE001
            print(f"frase: {e}")


class Spotter:
    """Le a telemetria 20x por segundo e fala lado a lado e bandeiras."""

    def __init__(self, telemetria, frases: Frases, log=print):
        self.t = telemetria
        self.frases = frases
        self.log = log
        self.ativo = True
        self.estado = (0, 0)
        self._mudou_em = 0.0
        self._pendente = None
        self.bandeira = None
        self._azul_em = 0.0

    def iniciar(self):
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while True:
            time.sleep(0.05)
            if not self.ativo:
                continue
            try:
                self._passo()
            except Exception as e:  # noqa: BLE001
                print(f"spotter: {e}")
                time.sleep(1)

    def _lados(self, d):
        """(carros a esquerda, carros a direita) colados no seu carro."""
        j = self.t._jogador_idx(d)
        eu = d.mParticipantInfo[j]
        px, pz = eu.mWorldPosition[0], eu.mWorldPosition[2]
        rot = d.mOrientation[1]
        if rot < 0:
            rot += 2 * math.pi
        rot = 2 * math.pi - rot
        c, s = math.cos(rot), math.sin(rot)
        esq = dir_ = 0
        ja_esq, ja_dir = self.estado
        n = max(0, min(d.mNumParticipants, len(d.mParticipantInfo)))
        for i in range(n):
            if i == j:
                continue
            p = d.mParticipantInfo[i]
            if not p.mIsActive or d.mPitModes[i] != 0:
                continue
            dx, dz = p.mWorldPosition[0] - px, p.mWorldPosition[2] - pz
            x = c * dx + s * dz     # lateral: < 0 direita, > 0 esquerda
            z = c * dz - s * dx     # longitudinal: > 0 atras
            if abs(x) > ZONA or abs(x) < LARGURA * 0.8:
                continue
            ja = ja_dir if x < 0 else ja_esq
            limite = COMPRIMENTO + (FOLGA_LIVRE if ja else 0)
            if (z < 0 and -z < limite) or (z >= 0 and z < limite + 0.5):
                if x < 0:
                    dir_ += 1
                else:
                    esq += 1
        return min(esq, 2), min(dir_, 2)

    def _passo(self):
        with self.t.lock:
            d = self.t.dados
            if d is None or d.mGameState != 2 or d.mPitMode != 0 or d.mSpeed < 10:
                if self.estado != (0, 0):
                    self.estado = (0, 0)
                return
            lados = self._lados(d)
            bandeira = d.mHighestFlagColour
        agora = time.monotonic()
        # lado a lado: so fala se o estado se mantem por 0,2 s (evita piscar)
        if lados != self.estado:
            if self._pendente != lados:
                self._pendente, self._mudou_em = lados, agora
            elif agora - self._mudou_em > 0.2:
                antes, self.estado, self._pendente = self.estado, lados, None
                self._falar_lados(antes, lados)
        else:
            self._pendente = None
        # bandeiras (6 amarela, 7 amarela dupla, 2 azul, 1 verde)
        if bandeira != self.bandeira:
            antes, self.bandeira = self.bandeira, bandeira
            if bandeira == 6:
                self.frases.tocar("amarela")
            elif bandeira == 7:
                self.frases.tocar("amarela_dupla")
            elif bandeira == 2 and agora - self._azul_em > 20:
                self._azul_em = agora
                self.frases.tocar("azul")
            elif bandeira == 1 and antes in (6, 7):
                self.frases.tocar("verde")

    def _falar_lados(self, antes, agora):
        esq, dir_ = agora
        if esq and dir_:
            self.frases.tocar("tres_meio")
        elif esq >= 2:
            self.frases.tocar("tres_esq")
        elif dir_ >= 2:
            self.frases.tocar("tres_dir")
        elif esq and not antes[0]:
            self.frases.tocar("esquerda")
        elif dir_ and not antes[1]:
            self.frases.tocar("direita")
        elif not esq and not dir_ and (antes[0] or antes[1]):
            self.frases.tocar("livre")
