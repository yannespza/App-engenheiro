"""Janela do AMS2 Engenheiro: mostra se esta conectado, o que foi dito e minimiza sozinha.

A conversa por voz roda numa thread separada (asyncio); a janela (tkinter) fica na
thread principal e so le uma fila de mensagens a cada 100 ms.
"""
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox
from tkinter.scrolledtext import ScrolledText

FUNDO = "#15171c"
CARTAO = "#1f232b"
TEXTO = "#e8e8e8"
APAGADO = "#9aa0a6"
CORES = {"conectando": "#f0b429", "conectado": "#3ecf6e", "ouvindo": "#4da3ff",
         "erro": "#ef5350", "parado": APAGADO}


class Janela:
    def __init__(self, versao, ptt_texto="", minimizar_ao_conectar=True):
        self.fila = queue.Queue()
        self.minimizar_ao_conectar = minimizar_ao_conectar
        self._ja_minimizou = False
        self._estado = "conectando"
        self.ouvindo = lambda: False   # trocado pelo engenheiro (push-to-talk apertado?)
        self.linha_jogo = lambda: ""   # trocado pelo engenheiro (pista, carro, posicao)

        self.raiz = tk.Tk()
        self.raiz.title(f"AMS2 Engenheiro {versao}")
        self.raiz.configure(bg=FUNDO)
        self.raiz.geometry("520x420")
        self.raiz.minsize(420, 300)
        self.raiz.protocol("WM_DELETE_WINDOW", self._fechar)

        topo = tk.Frame(self.raiz, bg=CARTAO, padx=14, pady=12)
        topo.pack(fill="x", padx=10, pady=(10, 6))
        self.bolinha = tk.Label(topo, text="●", font=("Segoe UI", 22), bg=CARTAO, fg=CORES["conectando"])
        self.bolinha.pack(side="left")
        caixa = tk.Frame(topo, bg=CARTAO)
        caixa.pack(side="left", padx=10, fill="x", expand=True)
        self.lbl_status = tk.Label(caixa, text="Conectando ao Gemini...", font=("Segoe UI", 14, "bold"),
                                   bg=CARTAO, fg=TEXTO, anchor="w")
        self.lbl_status.pack(fill="x")
        self.lbl_ptt = tk.Label(caixa, text=ptt_texto, font=("Segoe UI", 9), bg=CARTAO, fg=APAGADO, anchor="w")
        self.lbl_ptt.pack(fill="x")
        self.lbl_jogo = tk.Label(caixa, text="AMS2: aguardando o jogo", font=("Segoe UI", 9),
                                 bg=CARTAO, fg=APAGADO, anchor="w")
        self.lbl_jogo.pack(fill="x")

        self.log = ScrolledText(self.raiz, height=10, bg=CARTAO, fg=TEXTO, insertbackground=TEXTO,
                                font=("Consolas", 10), relief="flat", wrap="word", state="disabled")
        self.log.pack(fill="both", expand=True, padx=10, pady=4)
        for tag, cor in (("voce", "#4da3ff"), ("eng", "#3ecf6e"), ("info", APAGADO), ("erro", "#ef5350")):
            self.log.tag_configure(tag, foreground=cor)

        rodape = tk.Frame(self.raiz, bg=FUNDO)
        rodape.pack(fill="x", padx=10, pady=(4, 10))
        estilo = dict(bg=CARTAO, fg=TEXTO, activebackground="#2b313c", activeforeground=TEXTO,
                      relief="flat", padx=10, pady=4, font=("Segoe UI", 9))
        tk.Button(rodape, text="Minimizar", command=self.raiz.iconify, **estilo).pack(side="left")
        tk.Button(rodape, text="Sair", command=self._fechar, **estilo).pack(side="right")

        self.raiz.after(100, self._tick)
        self.raiz.after(1000, self._tick_jogo)

    # chamados de qualquer thread -------------------------------------------
    def status(self, estado, texto):
        self.fila.put(("status", estado, texto))

    def escrever(self, texto, tag="info"):
        self.fila.put(("log", tag, texto))

    def erro_fatal(self, texto):
        self.fila.put(("fatal", "erro", texto))

    # thread da janela ---------------------------------------------------------
    def _tick(self):
        try:
            while True:
                tipo, a, b = self.fila.get_nowait()
                if tipo == "status":
                    self._estado = a
                    self.lbl_status.config(text=b)
                    self.bolinha.config(fg=CORES.get(a, APAGADO))
                    if a == "conectado" and self.minimizar_ao_conectar and not self._ja_minimizou:
                        self._ja_minimizou = True
                        self.raiz.after(3000, self.raiz.iconify)
                elif tipo == "log":
                    self._log(b, a)
                elif tipo == "fatal":
                    self.lbl_status.config(text="Parado")
                    self.bolinha.config(fg=CORES["erro"])
                    self._log(b, "erro")
                    self.raiz.deiconify()
                    messagebox.showerror("AMS2 Engenheiro", b, parent=self.raiz)
        except queue.Empty:
            pass
        # bolinha azul enquanto o botao de falar esta apertado
        if self._estado == "conectado":
            self.bolinha.config(fg=CORES["ouvindo"] if self.ouvindo() else CORES["conectado"])
        self.raiz.after(100, self._tick)

    def _tick_jogo(self):
        try:
            self.lbl_jogo.config(text=self.linha_jogo() or "AMS2: aguardando o jogo")
        except Exception:
            pass
        self.raiz.after(2000, self._tick_jogo)

    def _log(self, texto, tag):
        self.log.config(state="normal")
        self.log.insert("end", texto.strip() + "\n", tag)
        linhas = int(self.log.index("end-1c").split(".")[0])
        if linhas > 500:
            self.log.delete("1.0", f"{linhas - 500}.0")
        self.log.see("end")
        self.log.config(state="disabled")

    def _fechar(self):
        self.raiz.destroy()
        os._exit(0)  # encerra audio, telemetria e conexao de uma vez

    def rodar(self, alvo):
        """Roda alvo() numa thread e a janela na thread principal."""
        def envolver():
            try:
                alvo()
            except SystemExit as e:
                if e.code not in (None, 0):
                    self.erro_fatal(str(e.code))
            except Exception as e:  # noqa: BLE001
                import traceback
                traceback.print_exc()
                self.erro_fatal(f"Deu erro: {type(e).__name__}: {e}")
        threading.Thread(target=envolver, daemon=True).start()
        self.raiz.mainloop()
