"""Janela do AMS2 Engenheiro: painel de corrida + conversa, minimiza ao conectar.

A conversa por voz roda numa thread separada (asyncio); a janela (tkinter) fica na
thread principal, le uma fila de mensagens a cada 100 ms e o painel 1x por segundo.
"""
import os
import queue
import threading
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox

# ---------------------------------------------------------------- tema
BG = "#0e1014"
CARD = "#171a21"
CARD2 = "#1d212a"
LINHA = "#262b36"
TEXTO = "#eef0f3"
APAGADO = "#8b93a1"
FRACO = "#5b6270"
ACENTO = "#ff3b30"      # vermelho de pit wall
VERDE = "#30d158"
AMARELO = "#ffd60a"
AZUL = "#0a84ff"
LARANJA = "#ff9f0a"
CORES = {"conectando": AMARELO, "conectado": VERDE, "ouvindo": AZUL, "erro": ACENTO, "parado": FRACO}
BANDEIRAS = {"amarela": AMARELO, "amarela_dupla": AMARELO, "azul": AZUL, "verde": VERDE,
             "vermelha": ACENTO, "quadriculada": TEXTO, "branca_ultima_volta": TEXTO,
             "branca_carro_lento": TEXTO, "preta": FRACO, "preta_e_branca": TEXTO,
             "preta_circulo_laranja": LARANJA}
NOME_BANDEIRA = {"amarela": "AMARELA", "amarela_dupla": "AMARELA DUPLA", "azul": "AZUL", "verde": "VERDE",
                 "vermelha": "VERMELHA", "quadriculada": "QUADRICULADA", "branca_ultima_volta": "ÚLTIMA VOLTA",
                 "branca_carro_lento": "CARRO LENTO", "preta": "PRETA", "preta_e_branca": "ADVERTÊNCIA",
                 "preta_circulo_laranja": "REPARO"}


def _fonte(raiz, *familias, tamanho=10, peso="normal"):
    disponiveis = set(tkfont.families(raiz))
    for f in familias:
        if f in disponiveis:
            return (f, tamanho, peso)
    return ("TkDefaultFont", tamanho, peso)


def _ret_arredondado(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2,
           x2 - r, y2, x1 + r, y2, x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


def _cor_desgaste(pct):
    if pct is None:
        return FRACO
    if pct < 30:
        return VERDE
    if pct < 55:
        return AMARELO
    if pct < 75:
        return LARANJA
    return ACENTO


def _cor_temp(c):
    if not c:
        return FRACO
    if c < 60:
        return AZUL
    if c <= 105:
        return VERDE
    if c <= 120:
        return LARANJA
    return ACENTO


class Card(tk.Canvas):
    """Cartao com cantos arredondados desenhado num Canvas (redesenha ao redimensionar)."""

    def __init__(self, pai, titulo, fontes, altura=118):
        super().__init__(pai, height=altura, bg=BG, highlightthickness=0, bd=0)
        self.titulo, self.f = titulo, fontes
        self.dados = {}
        self.bind("<Configure>", lambda e: self.redesenhar())

    def atualizar(self, **dados):
        if dados != self.dados:
            self.dados = dados
            self.redesenhar()

    def redesenhar(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w < 20:
            return
        _ret_arredondado(self, 1, 1, w - 1, h - 1, 14, fill=CARD, outline=LINHA)
        self.create_text(16, 16, text=self.titulo.upper(), anchor="nw", fill=APAGADO, font=self.f["rotulo"])
        self.desenhar(w, h)

    def desenhar(self, w, h):
        d = self.dados
        valor = d.get("valor") or "—"
        self.create_text(16, 34, text=valor, anchor="nw", fill=d.get("cor", TEXTO), font=self.f["grande"])
        if d.get("extra"):
            bbox = self.bbox(self.find_all()[-1])
            self.create_text(bbox[2] + 4, bbox[3] - 8, text=d["extra"], anchor="sw", fill=APAGADO,
                             font=self.f["medio"])
        if d.get("sub"):
            self.create_text(16, h - 14, text=d["sub"], anchor="sw", fill=APAGADO, font=self.f["pequeno"])
        if d.get("barra") is not None:
            x1, x2, y = 16, w - 16, h - 36
            _ret_arredondado(self, x1, y, x2, y + 6, 3, fill=LINHA, outline="")
            frac = max(0.0, min(1.0, d["barra"]))
            if frac > 0.01:
                _ret_arredondado(self, x1, y, x1 + max(8, (x2 - x1) * frac), y + 6, 3,
                                 fill=d.get("cor_barra", VERDE), outline="")


class CardPneus(Card):
    def desenhar(self, w, h):
        desg = self.dados.get("desgaste") or [None] * 4
        temps = self.dados.get("temps") or [None] * 4
        cw, ch, gx, gy = 46, 28, 10, 8
        total_w = cw * 2 + gx
        x0 = 16
        y0 = 40
        for i in range(4):
            cx = x0 + (i % 2) * (cw + gx)
            cy = y0 + (i // 2) * (ch + gy)
            cor = _cor_desgaste(desg[i])
            _ret_arredondado(self, cx, cy, cx + cw, cy + ch, 6, fill=CARD2, outline=cor, width=2)
            self.create_text(cx + cw / 2, cy + ch / 2, text=f"{desg[i]}%" if desg[i] is not None else "—",
                             fill=TEXTO, font=self.f["pequeno_b"])
        # temperaturas ao lado
        tx = x0 + total_w + 28
        for i in range(4):
            ty = y0 + (i // 2) * (ch + gy) + ch / 2
            dx = (i % 2) * 56
            t = temps[i]
            self.create_text(tx + dx, ty, text=f"{t}°" if t else "—", anchor="w",
                             fill=_cor_temp(t), font=self.f["pequeno_b"])


class CardRival(Card):
    def desenhar(self, w, h):
        d = self.dados
        if not d.get("nome"):
            self.create_text(16, 40, text="—", anchor="nw", fill=FRACO, font=self.f["grande"])
            return
        gap = d.get("gap")
        txt = "…" if gap is None else (f"-{gap:.1f}s" if d.get("lado") == "frente" else f"+{gap:.1f}s")
        self.create_text(16, 34, text=txt, anchor="nw", fill=d.get("cor", TEXTO), font=self.f["grande"])
        self.create_text(16, h - 12, text=f"P{d.get('pos')}  {d['nome']}", anchor="sw", fill=APAGADO,
                         font=self.f["pequeno"])
        if d.get("punicao"):
            self.create_text(w - 12, 16, text="PUNIDO", anchor="ne", fill=LARANJA, font=self.f["rotulo"])
        # setores contra ele: verde = voce ganha, vermelho = voce perde
        for i, x in enumerate(d.get("setores") or []):
            cor = VERDE if x <= -0.05 else (ACENTO if x >= 0.05 else APAGADO)
            self.create_text(16 + i * (w - 28) / 3, h - 31, text=f"S{i + 1} {x:+.1f}", anchor="sw", fill=cor,
                             font=self.f["rotulo"])


class Janela:
    def __init__(self, versao, ptt_texto="", minimizar_ao_conectar=True):
        self.fila = queue.Queue()
        self.minimizar_ao_conectar = minimizar_ao_conectar
        self._ja_minimizou = False
        self._estado = "conectando"
        self.ouvindo = lambda: False   # trocado pelo engenheiro (push-to-talk apertado?)
        self.linha_jogo = lambda: ""   # compatibilidade
        self.painel = lambda: None     # trocado pelo engenheiro: dict da Telemetria.painel()
        self.ler_acerto = lambda: None  # trocado pelo engenheiro

        self.raiz = tk.Tk()
        self.raiz.title(f"AMS2 Engenheiro {versao}")
        self.raiz.configure(bg=BG)
        self.raiz.geometry("820x640")
        self.raiz.minsize(700, 560)
        self.raiz.protocol("WM_DELETE_WINDOW", self._fechar)
        r = self.raiz
        self.f = {
            "titulo": _fonte(r, "Bahnschrift SemiBold", "Segoe UI Semibold", "DejaVu Sans", tamanho=15, peso="bold"),
            "grande": _fonte(r, "Bahnschrift SemiBold", "Segoe UI Semibold", "DejaVu Sans", tamanho=24, peso="bold"),
            "medio": _fonte(r, "Bahnschrift", "Segoe UI", "DejaVu Sans", tamanho=12),
            "rotulo": _fonte(r, "Bahnschrift", "Segoe UI", "DejaVu Sans", tamanho=8, peso="bold"),
            "pequeno": _fonte(r, "Segoe UI", "DejaVu Sans", tamanho=9),
            "pequeno_b": _fonte(r, "Segoe UI Semibold", "DejaVu Sans", tamanho=9, peso="bold"),
            "chat": _fonte(r, "Segoe UI", "DejaVu Sans", tamanho=10),
            "chat_b": _fonte(r, "Segoe UI Semibold", "DejaVu Sans", tamanho=10, peso="bold"),
        }

        # ---- topo: marca + status
        topo = tk.Frame(r, bg=BG)
        topo.pack(fill="x", padx=18, pady=(14, 6))
        marca = tk.Canvas(topo, width=10, height=34, bg=BG, highlightthickness=0)
        marca.create_rectangle(0, 2, 5, 32, fill=ACENTO, outline="")
        marca.pack(side="left")
        tit = tk.Frame(topo, bg=BG)
        tit.pack(side="left", padx=8)
        tk.Label(tit, text="AMS2 ENGENHEIRO", bg=BG, fg=TEXTO, font=self.f["titulo"]).pack(anchor="w")
        self.lbl_sessao = tk.Label(tit, text=f"v{versao}  ·  aguardando o jogo", bg=BG, fg=APAGADO,
                                   font=self.f["pequeno"])
        self.lbl_sessao.pack(anchor="w")
        self.pilula = tk.Canvas(topo, width=250, height=34, bg=BG, highlightthickness=0)
        self.pilula.pack(side="right")
        self._texto_status = "Conectando ao Gemini..."
        self._desenhar_pilula()

        # ---- faixa de bandeira (some quando nao ha)
        self.faixa = tk.Label(r, text="", bg=BG, fg=BG, font=self.f["rotulo"], pady=3)
        self.faixa.pack(fill="x", padx=18)

        # ---- cartoes
        grade = tk.Frame(r, bg=BG)
        grade.pack(fill="x", padx=12)
        for c in range(4):
            grade.columnconfigure(c, weight=1, uniform="c")
        self.c_pos = Card(grade, "Posição", self.f)
        self.c_volta = Card(grade, "Volta", self.f)
        self.c_tempo = Card(grade, "Última volta", self.f)
        self.c_fuel = Card(grade, "Combustível", self.f)
        self.c_frente = CardRival(grade, "Carro da frente", self.f)
        self.c_tras = CardRival(grade, "Carro de trás", self.f)
        self.c_pneus = CardPneus(grade, "Pneus  ·  desgaste / temp", self.f)
        self.c_pneus.grid(row=1, column=2, columnspan=2, sticky="nsew", padx=6, pady=6)
        for i, c in enumerate((self.c_pos, self.c_volta, self.c_tempo, self.c_fuel)):
            c.grid(row=0, column=i, sticky="nsew", padx=6, pady=6)
        self.c_frente.grid(row=1, column=0, sticky="nsew", padx=6, pady=6)
        self.c_tras.grid(row=1, column=1, sticky="nsew", padx=6, pady=6)

        # ---- rodape
        rod = tk.Frame(r, bg=BG)
        rod.pack(side="bottom", fill="x", padx=18, pady=12)
        estilo = dict(bg=CARD2, fg=TEXTO, activebackground=LINHA, activeforeground=TEXTO,
                      relief="flat", bd=0, padx=14, pady=6, font=self.f["pequeno_b"], cursor="hand2")
        tk.Button(rod, text="Minimizar", command=self.raiz.iconify, **estilo).pack(side="left")
        tk.Button(rod, text="Ler acerto", command=lambda: self.ler_acerto(), **estilo).pack(side="left", padx=8)
        tk.Button(rod, text="Sair", command=self._fechar, **dict(estilo, bg="#3a1414",
                  activebackground="#5a1c1c")).pack(side="right")

        # ---- radio (conversa)
        cab = tk.Frame(r, bg=BG)
        cab.pack(fill="x", padx=18, pady=(10, 4))
        tk.Label(cab, text="RÁDIO", bg=BG, fg=APAGADO, font=self.f["rotulo"]).pack(side="left")
        self.lbl_ptt = tk.Label(cab, text=ptt_texto, bg=BG, fg=FRACO, font=self.f["pequeno"])
        self.lbl_ptt.pack(side="right")
        moldura = tk.Frame(r, bg=LINHA, padx=1, pady=1)
        moldura.pack(fill="both", expand=True, padx=18)
        self.log = tk.Text(moldura, bg=CARD, fg=TEXTO, insertbackground=TEXTO, font=self.f["chat"],
                           relief="flat", wrap="word", state="disabled", padx=12, pady=10,
                           spacing1=2, spacing3=6, highlightthickness=0, bd=0)
        barra = tk.Scrollbar(moldura, command=self.log.yview, bg=CARD, troughcolor=CARD,
                             activebackground=LINHA, relief="flat", bd=0, width=10)
        self.log.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.log.pack(side="left", fill="both", expand=True)
        self.log.tag_configure("quem_voce", foreground=AZUL, font=self.f["chat_b"])
        self.log.tag_configure("quem_eng", foreground=VERDE, font=self.f["chat_b"])
        self.log.tag_configure("quem_aviso", foreground=LARANJA, font=self.f["chat_b"])
        self.log.tag_configure("info", foreground=FRACO)
        self.log.tag_configure("erro", foreground=ACENTO)
        self.log.tag_configure("voce", foreground=TEXTO)
        self.log.tag_configure("eng", foreground=TEXTO)
        self.log.tag_configure("aviso", foreground="#d6d9de")

        self.raiz.after(100, self._tick)
        self.raiz.after(600, self._tick_painel)

    # chamados de qualquer thread -------------------------------------------
    def status(self, estado, texto):
        self.fila.put(("status", estado, texto))

    def escrever(self, texto, tag="info"):
        self.fila.put(("log", tag, texto))

    def erro_fatal(self, texto):
        self.fila.put(("fatal", "erro", texto))

    # thread da janela ---------------------------------------------------------
    def _desenhar_pilula(self):
        cv = self.pilula
        cv.delete("all")
        cor = CORES.get(self._estado, FRACO)
        if self._estado == "conectado" and self.ouvindo():
            cor, texto = AZUL, "Ouvindo você..."
        else:
            texto = self._texto_status
        largura = min(250, 46 + tkfont.Font(font=self.f["pequeno_b"]).measure(texto))
        x1 = 250 - largura
        _ret_arredondado(cv, x1, 3, 249, 31, 14, fill=CARD, outline=LINHA)
        cv.create_oval(x1 + 14, 12, x1 + 24, 22, fill=cor, outline="")
        cv.create_text(x1 + 32, 17, text=texto, anchor="w", fill=TEXTO, font=self.f["pequeno_b"])

    def _tick(self):
        try:
            while True:
                tipo, a, b = self.fila.get_nowait()
                if tipo == "status":
                    self._estado = a
                    self._texto_status = b.replace("Conectado. Engenheiro no rádio.", "No rádio")
                    if a == "conectado" and self.minimizar_ao_conectar and not self._ja_minimizou:
                        self._ja_minimizou = True
                        self.raiz.after(3000, self.raiz.iconify)
                elif tipo == "log":
                    self._log(b, a)
                elif tipo == "fatal":
                    self._estado, self._texto_status = "erro", "Parado"
                    self._log(b, "erro")
                    self.raiz.deiconify()
                    messagebox.showerror("AMS2 Engenheiro", b, parent=self.raiz)
        except queue.Empty:
            pass
        self._desenhar_pilula()
        self.raiz.after(100, self._tick)

    def _tick_painel(self):
        try:
            self._atualizar_painel(self.painel())
        except Exception:
            pass
        self.raiz.after(1000, self._tick_painel)

    def _atualizar_painel(self, p):
        if not p:
            self.lbl_sessao.config(text="aguardando o jogo")
            for c in (self.c_pos, self.c_volta, self.c_tempo, self.c_fuel, self.c_frente, self.c_tras, self.c_pneus):
                c.atualizar()
            self.faixa.config(text="", bg=BG)
            return
        sess = (p.get("sessao") or "").replace("_", " ")
        self.lbl_sessao.config(text="  ·  ".join(x for x in (p.get("pista"), p.get("carro"), sess) if x))
        self.c_pos.atualizar(valor=f"P{p['pos']}" if p.get("pos") else None,
                             extra=f"/{p['total']}" if p.get("total") else None)
        if p.get("voltas"):
            self.c_volta.atualizar(valor=str(p.get("volta") or "—"), extra=f"/{p['voltas']}",
                                   barra=(p.get("volta") or 0) / p["voltas"], cor_barra=AZUL)
        else:
            self.c_volta.atualizar(valor=str(p.get("volta") or "—"),
                                   sub=f"faltam {p['tempo_restante']}" if p.get("tempo_restante") else None)
        self.c_tempo.atualizar(valor=p.get("ultima"), sub=f"melhor {p['melhor']}" if p.get("melhor") else None)
        fuel = p.get("fuel_l")
        sub = None
        cor_barra = VERDE
        if p.get("fuel_voltas") is not None:
            sub = f"≈ {p['fuel_voltas']:.1f} voltas"
            if p.get("falta_l"):
                sub = f"≈ {p['fuel_voltas']:.0f} v  ·  faltam {p['falta_l']:.0f} L"
                cor_barra = LARANJA
            if p["fuel_voltas"] < 2:
                cor_barra = ACENTO
        self.c_fuel.atualizar(valor=f"{fuel:.0f} L" if fuel is not None else None, sub=sub,
                              barra=p.get("fuel_pct"), cor_barra=cor_barra)
        fr, tr = p.get("frente") or {}, p.get("tras") or {}
        self.c_frente.atualizar(lado="frente", **fr)
        cor_tras = ACENTO if tr.get("gap") is not None and tr["gap"] < 1.0 else TEXTO
        self.c_tras.atualizar(lado="tras", cor=cor_tras, **tr)
        self.c_pneus.atualizar(desgaste=p.get("desgaste"), temps=p.get("temp_pneus"))
        # faixa: bandeira, box pedido ou chuva
        band = p.get("bandeira") or ""
        if band in NOME_BANDEIRA:
            cor = BANDEIRAS[band]
            self.faixa.config(text=f"BANDEIRA {NOME_BANDEIRA[band]}", bg=cor,
                              fg=BG if cor in (AMARELO, TEXTO, VERDE, LARANJA) else TEXTO)
        elif p.get("punicao"):
            self.faixa.config(text=f"PUNIÇÃO  ·  {p['punicao'].upper()}", bg=LARANJA, fg=BG)
        elif p.get("box_pedido"):
            self.faixa.config(text="BOX PEDIDO  ·  entra no fim desta volta", bg=ACENTO, fg=TEXTO)
        elif (p.get("chuva") or 0) > 0.08:
            self.faixa.config(text="CHUVA NA PISTA", bg=AZUL, fg=TEXTO)
        else:
            self.faixa.config(text="", bg=BG)

    def _log(self, texto, tag):
        texto = texto.strip()
        self.log.config(state="normal")
        if tag in ("voce", "eng"):
            quem, _, resto = texto.partition(": ")
            self.log.insert("end", quem.upper() + "  ", "quem_" + tag)
            self.log.insert("end", resto + "\n", tag)
        elif texto.startswith("[aviso]"):
            self.log.insert("end", "AVISO  ", "quem_aviso")
            self.log.insert("end", texto[7:].strip() + "\n", "aviso")
        else:
            self.log.insert("end", texto + "\n", tag)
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
