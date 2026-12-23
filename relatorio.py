"""Relatorio pos-corrida e entrevista (v0.14).

Grava volta a volta do jogador (tempo, posicao, combustivel, box, volta invalida). No fim da corrida
salva um relatorio HTML em %APPDATA%/AMS2 Engenheiro/relatorios e manda o engenheiro oferecer a
entrevista de "reporter" no rádio.
"""
import html
import statistics
import time

import ams2_shm as shm

CORRIDA, TERMINOU = 5, 3


def _fmt(seg):
    if not seg or seg <= 0:
        return "-"
    m, s = divmod(seg, 60)
    return f"{int(m)}:{s:06.3f}" if m else f"{s:.3f}"


class Relatorio:
    def __init__(self, pasta=None):
        self.pasta = pasta
        self.limpar()

    def limpar(self):
        self.voltas = []
        self.feitas = None
        self.pos_largada = None
        self.fuel_inicio = None
        self.fuel_largada = None
        self.no_box = False
        self.paradas = 0
        self.feito = False
        self.ultimo = None
        self.arquivo = None

    def atualizar(self, tel, d):
        if d.mGameState != 2 or d.mSessionState != CORRIDA or self.feito:
            return
        j = tel._jogador_idx(d)
        p = d.mParticipantInfo[j]
        fuel = d.mFuelLevel * d.mFuelCapacity
        if self.pos_largada is None and d.mRaceState in (1, 2):
            self.pos_largada = p.mRacePosition
            self.fuel_largada = fuel
        if self.feitas is None:
            self.feitas = p.mLapsCompleted
            self.fuel_inicio = fuel
        box = d.mPitMode in (1, 2, 3)
        if box and not self.no_box and d.mRaceState == 2:
            self.paradas += 1
        self.no_box = box
        if p.mLapsCompleted != self.feitas:
            if p.mLapsCompleted == self.feitas + 1:
                gasto = self.fuel_inicio - fuel if self.fuel_inicio is not None else None
                self.voltas.append({
                    "volta": p.mLapsCompleted, "tempo": d.mLastLapTime, "pos": p.mRacePosition,
                    "fuel": round(fuel, 1), "gasto": round(gasto, 2) if gasto and gasto > 0 else None,
                    "box": bool(d.mPitMode != 0 or (self.voltas and self.voltas[-1].get("_box_aberto"))),
                    "invalida": bool(d.mLapInvalidated),
                })
            self.feitas = p.mLapsCompleted
            self.fuel_inicio = fuel
        if self.voltas and box:
            self.voltas[-1]["_box_aberto"] = True
        if not self.feito and d.mRaceState == TERMINOU:
            self.feito = True
            self.ultimo = self._montar(tel, d, p)
            self._salvar_html(d)
            tel.eventos.append("[entrevista] Depois de reagir ao resultado, pergunte se ele quer a entrevista de "
                               "fim de corrida. Se quiser, chame a ferramenta relatorio_corrida e faca como um reporter "
                               "de TV: uma pergunta por vez (no maximo tres), sobre os momentos da corrida.")

    def _montar(self, tel, d, p):
        tempos = [v["tempo"] for v in self.voltas if v["tempo"] > 0 and not v["box"] and not v["invalida"]]
        tempos_sem_1 = tempos[1:] if len(tempos) > 3 else tempos
        r = {
            "pista": shm.texto(d.mTranslatedTrackLocation) or shm.texto(d.mTrackLocation),
            "carro": shm.texto(d.mCarName),
            "data": time.strftime("%d/%m/%Y %H:%M"),
            "largou": self.pos_largada, "terminou": p.mRacePosition,
            "carros": len([1 for i in range(max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX)))
                           if d.mParticipantInfo[i].mIsActive]),
            "voltas": len(self.voltas), "paradas": self.paradas,
            "melhor_volta": _fmt(min(tempos)) if tempos else "-",
            "volta_da_melhor": next((v["volta"] for v in self.voltas if tempos and v["tempo"] == min(tempos)), None),
            "media": _fmt(statistics.mean(tempos_sem_1)) if tempos_sem_1 else "-",
            "regularidade_s": round(statistics.pstdev(tempos_sem_1), 2) if len(tempos_sem_1) > 1 else None,
            "voltas_invalidas": sum(1 for v in self.voltas if v["invalida"]),
            "combustivel_usado_l": round(self.fuel_largada - d.mFuelLevel * d.mFuelCapacity, 1)
            if self.fuel_largada and not self.paradas else None,
        }
        n = max(0, min(d.mNumParticipants, shm.STORED_PARTICIPANTS_MAX))
        rapidas = [(d.mFastestLapTimes[i], shm.texto(d.mParticipantInfo[i].mName)) for i in range(n)
                   if d.mParticipantInfo[i].mIsActive and d.mFastestLapTimes[i] > 0]
        if rapidas:
            t, nome = min(rapidas)
            r["volta_mais_rapida_da_corrida"] = f"{nome} {_fmt(t)}"
        # momentos: maiores ganhos e perdas de posicao numa volta
        momentos = []
        ant = self.pos_largada
        for v in self.voltas:
            if ant is not None and v["pos"] != ant:
                momentos.append({"volta": v["volta"], "de": ant, "para": v["pos"], "box": bool(v["box"])})
            ant = v["pos"]
        r["mudancas_de_posicao"] = momentos[-12:]
        r["pilotagem"] = tel.dinamica.para_relatorio()
        r["ganhou_posicoes"] = (self.pos_largada - p.mRacePosition) if self.pos_largada else None
        return r

    def _salvar_html(self, d):
        if not self.pasta or not self.ultimo:
            return
        r = self.ultimo
        try:
            self.pasta.mkdir(parents=True, exist_ok=True)
            nome = time.strftime("%Y-%m-%d_%H%M") + "_" + "".join(ch for ch in r["pista"] if ch.isalnum())[:30] + ".html"
            self.arquivo = self.pasta / nome
            self.arquivo.write_text(_html(r, self.voltas), encoding="utf-8")
        except Exception as e:
            print("relatorio:", e)

    def consulta(self, tel, d):
        if self.ultimo:
            r = dict(self.ultimo)
            if self.arquivo:
                r["arquivo"] = str(self.arquivo)
            return r
        if d.mSessionState == CORRIDA and self.voltas:
            return {"parcial": True, **self._montar(tel, d, d.mParticipantInfo[tel._jogador_idx(d)])}
        return {"erro": "Ainda nao tenho uma corrida terminada nesta sessao."}


def _html(r, voltas):
    e = html.escape
    tempos = [v["tempo"] for v in voltas if v["tempo"] > 0]
    tmin, tmax = (min(tempos), max(tempos)) if tempos else (0, 1)
    linhas = []
    for v in voltas:
        w = 100 if tmax == tmin else 30 + 70 * (v["tempo"] - tmin) / (tmax - tmin)
        cor = "#ff9f0a" if v["box"] else ("#5b6270" if v["invalida"] else ("#30d158" if v["tempo"] == tmin else "#0a84ff"))
        linhas.append(f"<tr><td>{v['volta']}</td><td>P{v['pos']}</td><td>{_fmt(v['tempo'])}</td>"
                      f"<td><div class='b' style='width:{w:.0f}%;background:{cor}'></div></td>"
                      f"<td>{v['fuel']} L</td><td>{'box' if v['box'] else ('inválida' if v['invalida'] else '')}</td></tr>")
    ganho = r.get("ganhou_posicoes")
    ganho_txt = "-" if ganho is None else (f"+{ganho}" if ganho > 0 else str(ganho))
    cards = [("Largou", f"P{r['largou']}" if r["largou"] else "-"), ("Terminou", f"P{r['terminou']} de {r['carros']}"),
             ("Posições", ganho_txt), ("Melhor volta", r["melhor_volta"]), ("Média", r["media"]),
             ("Regularidade", f"±{r['regularidade_s']} s" if r["regularidade_s"] is not None else "-"),
             ("Paradas", str(r["paradas"])), ("Voltas inválidas", str(r["voltas_invalidas"])),
             ("Toques", str(r["pilotagem"]["toques"])), ("Saídas de pista", str(r["pilotagem"]["saidas_de_pista"]))]
    return f"""<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Relatório · {e(r['pista'])}</title>
<style>body{{background:#0e1014;color:#eef0f3;font-family:Bahnschrift,"Segoe UI",system-ui,sans-serif;max-width:900px;margin:auto;padding:24px}}
h1{{font-size:22px;letter-spacing:2px;border-left:5px solid #ff3b30;padding-left:12px}}.sub{{color:#8b93a1;margin:4px 0 18px 17px}}
.g{{display:grid;grid-template-columns:repeat(auto-fill,minmax(160px,1fr));gap:10px}}
.c{{background:#171a21;border-radius:14px;padding:12px}}.c span{{font-size:11px;letter-spacing:1.5px;color:#8b93a1;text-transform:uppercase}}
.c b{{display:block;font-size:24px;margin-top:4px}}table{{width:100%;border-collapse:collapse;margin-top:18px;font-variant-numeric:tabular-nums}}
td,th{{padding:6px 8px;border-bottom:1px solid #262b36;text-align:left;font-size:14px}}th{{color:#8b93a1;font-weight:400}}
.b{{height:10px;border-radius:5px}}td:nth-child(4){{width:40%}}</style></head><body>
<h1>RELATÓRIO DE CORRIDA</h1><div class="sub">{e(r['pista'])} · {e(r['carro'])} · {e(r['data'])}
{(' · volta mais rápida: ' + e(r['volta_mais_rapida_da_corrida'])) if r.get('volta_mais_rapida_da_corrida') else ''}</div>
<div class="g">{''.join(f'<div class="c"><span>{e(a)}</span><b>{e(b)}</b></div>' for a, b in cards)}</div>
<table><tr><th>Volta</th><th>Pos</th><th>Tempo</th><th></th><th>Combustível</th><th></th></tr>{''.join(linhas)}</table>
</body></html>"""
