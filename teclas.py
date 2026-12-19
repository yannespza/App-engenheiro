"""Envia teclas para o AMS2 navegar no menu de box (ICM).

Usa pydirectinput (scan codes), que jogos DirectX aceitam.
Seguranca: so aperta teclas com a janela do AMS2 em primeiro plano, e
para na hora se o foco sair do jogo no meio da macro.
"""
import ctypes
import os
import re
import sys
import time

try:
    import pydirectinput
    pydirectinput.PAUSE = 0
    pydirectinput.FAILSAFE = False
except ImportError:  # permite testar fora do Windows
    pydirectinput = None

_MULT = re.compile(r"^\{MULTIPLE,([^}]+)\}(.+)$")
_ESPERA = re.compile(r"^\{ESPERA,(\d+)\}$")
EXES_DO_JOGO = {"ams2avx.exe", "ams2.exe"}


class ForaDoJogo(Exception):
    pass


def exe_em_primeiro_plano():
    """Nome do executavel da janela em foco (Windows), ou None."""
    if sys.platform != "win32":
        return None
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = ctypes.c_ulong()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    h = kernel32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        tam = ctypes.c_ulong(1024)
        if kernel32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(tam)):
            return os.path.basename(buf.value).lower()
        return None
    finally:
        kernel32.CloseHandle(h)


class Macros:
    def __init__(self, config, simular=False):
        self.teclas = config["teclas_do_jogo"]
        self.macros = config["macros"]
        self.config_opcoes_pneus = config.get("opcoes_pneus", ["Nenhum", "Slick duro", "Slick macio", "Intermediario", "Chuva", "Auto. por Clima"])
        self.t_tecla = config.get("tempo_tecla_ms", 80) / 1000
        self.t_pausa = config.get("pausa_entre_teclas_ms", 80) / 1000
        self.exes = {e.lower() for e in config.get("exes_do_jogo", EXES_DO_JOGO)}
        self.simular = simular or pydirectinput is None
        self.log = []

    def jogo_em_foco(self):
        if self.simular:
            return True
        return exe_em_primeiro_plano() in self.exes

    def _apertar(self, comando):
        tecla = self.teclas[comando]
        if self.simular:
            self.log.append(tecla)
            return
        if not self.jogo_em_foco():
            raise ForaDoJogo("O AMS2 saiu do primeiro plano; parei a macro no meio.")
        pydirectinput.keyDown(tecla)
        time.sleep(self.t_tecla)
        pydirectinput.keyUp(tecla)
        time.sleep(self.t_pausa)

    def executar(self, nome, **valores):
        """Executa uma macro do config. Valores preenchem {MULTIPLE,NOME}."""
        if nome not in self.macros:
            raise KeyError(f"Macro '{nome}' nao existe no config.json")
        if not self.jogo_em_foco():
            raise ForaDoJogo("O AMS2 nao esta em primeiro plano; nenhuma tecla foi apertada.")
        passos = 0
        for item in self.macros[nome]:
            e = _ESPERA.match(item)
            if e:
                if not self.simular:
                    time.sleep(int(e.group(1)) / 1000)
                continue
            m = _MULT.match(item)
            if m:
                qtd_txt, comando = m.group(1), m.group(2)
                qtd = int(valores[qtd_txt]) if qtd_txt in valores else int(qtd_txt)
            else:
                qtd, comando = 1, item
            for _ in range(max(0, qtd)):
                self._apertar(comando)
                passos += 1
        return passos
