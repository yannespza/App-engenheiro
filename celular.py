"""Painel no celular (v0.14): servidor HTTP na rede de casa com o mesmo visual da janela.

Abra no celular (mesmo Wi-Fi) o endereco que aparece no rádio da janela, ex.: http://192.168.0.10:8787
O Windows pode perguntar se libera o programa na rede: escolha "Redes privadas".
So leitura: a pagina so mostra os numeros, nao muda nada no jogo.
"""
import json
import socket
import threading
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGINA = r"""<!DOCTYPE html>
<html lang="pt-BR"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<meta name="theme-color" content="#0e1014"><title>AMS2 Engenheiro</title>
<style>
:root{--bg:#0e1014;--card:#171a21;--card2:#1d212a;--linha:#262b36;--texto:#eef0f3;--apagado:#8b93a1;--fraco:#5b6270;
--acento:#ff3b30;--verde:#30d158;--amarelo:#ffd60a;--azul:#0a84ff;--laranja:#ff9f0a}
*{box-sizing:border-box;margin:0;padding:0}
body{background:var(--bg);color:var(--texto);font-family:Bahnschrift,"Segoe UI",Roboto,system-ui,sans-serif;
padding:max(10px,env(safe-area-inset-top)) 10px 14px;-webkit-user-select:none;user-select:none}
header{display:flex;align-items:center;gap:10px;margin-bottom:8px}
header .barra{width:5px;height:30px;background:var(--acento);border-radius:3px}
header h1{font-size:15px;letter-spacing:2px;font-weight:700}
header .sub{font-size:12px;color:var(--apagado)}
#pill{margin-left:auto;font-size:11px;padding:4px 10px;border-radius:999px;background:var(--card2);color:var(--apagado)}
#faixa{display:none;text-align:center;font-weight:700;letter-spacing:2px;padding:6px;border-radius:10px;margin-bottom:8px;color:#000}
.grade{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.card{background:var(--card);border-radius:14px;padding:10px 12px;min-height:92px;position:relative;overflow:hidden}
.rot{font-size:10px;letter-spacing:1.5px;color:var(--apagado);text-transform:uppercase}
.grande{font-size:34px;font-weight:700;line-height:1.15;font-variant-numeric:tabular-nums}
.medio{font-size:22px;font-weight:700;font-variant-numeric:tabular-nums}
.peq{font-size:12px;color:var(--apagado);margin-top:2px}
.bar{height:6px;background:var(--linha);border-radius:3px;margin-top:8px;overflow:hidden}
.bar i{display:block;height:100%;background:var(--verde);border-radius:3px}
.pneus{display:grid;grid-template-columns:1fr 1fr;gap:6px;margin-top:6px}
.pneu{background:var(--card2);border-radius:10px;padding:6px;text-align:center}
.pneu b{font-size:18px}.pneu span{display:block;font-size:11px;color:var(--apagado)}
.setor{display:flex;justify-content:space-between;font-size:12px;font-weight:700;margin-top:6px;font-variant-numeric:tabular-nums}
.largo{grid-column:1/-1}
#radio{font-size:13px;line-height:1.45;max-height:30vh;overflow:auto}
#radio p{margin-top:4px}#radio .voce{color:var(--azul)}#radio .eng{color:var(--texto)}#radio .aviso{color:var(--amarelo)}
#off{display:none;color:var(--apagado);text-align:center;margin:30px 0}
</style></head><body>
<header><div class="barra"></div><div><h1>AMS2 ENGENHEIRO</h1><div class="sub" id="sessao">conectando...</div></div>
<div id="pill">●</div></header>
<div id="faixa"></div>
<div id="off">Sem dados do jogo agora. Entre na pista.</div>
<div class="grade" id="grade">
 <div class="card"><div class="rot">Posição</div><div class="grande" id="pos">-</div><div class="peq" id="total"></div></div>
 <div class="card"><div class="rot">Volta</div><div class="grande" id="volta">-</div><div class="peq" id="restam"></div><div class="bar"><i id="bvolta" style="width:0"></i></div></div>
 <div class="card"><div class="rot">Última volta</div><div class="medio" id="ult">-</div><div class="peq" id="melhor"></div></div>
 <div class="card"><div class="rot">Combustível</div><div class="medio" id="fuel">-</div><div class="peq" id="fuelv"></div><div class="bar"><i id="bfuel" style="width:0"></i></div></div>
 <div class="card"><div class="rot">Carro da frente</div><div class="medio" id="gf">-</div><div class="peq" id="nf"></div><div class="setor" id="sf"></div></div>
 <div class="card"><div class="rot">Carro de trás</div><div class="medio" id="gt">-</div><div class="peq" id="nt"></div><div class="setor" id="st"></div></div>
 <div class="card largo"><div class="rot">Pneus — desgaste e temperatura</div><div class="pneus" id="pneus"></div></div>
 <div class="card largo"><div class="rot">Rádio</div><div id="radio"></div></div>
</div>
<script>
const BAND={amarela:["AMARELA","#ffd60a"],amarela_dupla:["AMARELA DUPLA","#ffd60a"],azul:["AZUL","#0a84ff"],
verde:["VERDE","#30d158"],vermelha:["VERMELHA","#ff3b30"],quadriculada:["QUADRICULADA","#eef0f3"],
branca_ultima_volta:["ÚLTIMA VOLTA","#eef0f3"]};
const $=id=>document.getElementById(id);
function corDesg(w){return w<50?"#30d158":w<75?"#ffd60a":"#ff3b30"}
function gap(g){return g==null?"-":(g>=0?"+":"")+g.toFixed(1)+" s"}
function setores(id,r){$(id).innerHTML=((r&&r.setores)||[]).map((x,i)=>`<span style="color:${x<=-.05?"#30d158":x>=.05?"#ff3b30":"#8b93a1"}">S${i+1} ${x>=0?"+":"\u2212"}${Math.abs(x).toFixed(1)}</span>`).join("")}
function rival(r){return r?"P"+r.pos+" "+r.nome+(r.punicao?" · "+r.punicao:""):""}
let ultimoRadio=-1;
async function tick(){
 try{
  const r=await fetch("/painel.json",{cache:"no-store"});const j=await r.json();
  $("pill").textContent=j.status||"●";$("pill").style.color=j.status_cor||"#8b93a1";
  const p=j.painel;
  $("off").style.display=p?"none":"block";$("grade").style.opacity=p?1:.35;
  if(p){
   $("sessao").textContent=[p.pista,p.carro,p.sessao].filter(Boolean).join(" · ");
   $("pos").textContent="P"+(p.pos||"-");$("total").textContent="de "+(p.total||"-");
   $("volta").textContent=p.volta||"-";
   $("restam").textContent=p.voltas?("de "+p.voltas):(p.tempo_restante?("faltam "+p.tempo_restante):"");
   $("bvolta").style.width=p.voltas?Math.min(100,100*(p.volta-1)/p.voltas)+"%":"0";
   $("ult").textContent=p.ultima||"-";$("melhor").textContent="melhor "+(p.melhor||"-");
   $("fuel").textContent=p.fuel_l!=null?Math.round(p.fuel_l)+" L":"-";
   $("fuelv").textContent=(p.fuel_voltas!=null?p.fuel_voltas+" voltas":"")+(p.falta_l>0?" · faltam "+Math.round(p.falta_l)+" L":"");
   const fp=Math.max(0,Math.min(1,p.fuel_pct||0));$("bfuel").style.width=(fp*100)+"%";
   $("bfuel").style.background=fp<.15?"#ff3b30":fp<.3?"#ffd60a":"#30d158";
   $("gf").textContent=(p.frente&&p.frente.gap!=null)?"\u2212"+Math.abs(p.frente.gap).toFixed(1)+" s":"-";
   $("nf").textContent=rival(p.frente);setores("sf",p.frente);setores("st",p.tras);
   $("gt").textContent=p.tras?gap(p.tras.gap):"-";$("nt").textContent=rival(p.tras);
   $("gt").style.color=(p.tras&&p.tras.gap!=null&&p.tras.gap<1)?"#ff3b30":"#eef0f3";
   const nomes=["DE","DD","TE","TD"];
   $("pneus").innerHTML=(p.desgaste||[]).map((w,i)=>`<div class="pneu"><b style="color:${corDesg(w)}">${w}%</b><span>${nomes[i]} · ${p.temp_pneus[i]}°</span></div>`).join("");
   let f=$("faixa"),b=BAND[p.bandeira];
   if(b&&p.bandeira!=="verde"){f.style.display="block";f.textContent="BANDEIRA "+b[0];f.style.background=b[1]}
   else if(p.punicao){f.style.display="block";f.textContent="PUNIÇÃO: "+p.punicao.toUpperCase();f.style.background="#ff9f0a"}
   else if(p.box_pedido||(p.box&&p.box!=="nenhum")){f.style.display="block";f.textContent=p.box_pedido?"BOX PEDIDO":"BOX";f.style.background="#ff9f0a"}
   else f.style.display="none";
  }
  if(j.radio_n!==ultimoRadio){ultimoRadio=j.radio_n;
   $("radio").innerHTML=j.radio.map(([t,tag])=>`<p class="${tag}">${t.replace(/&/g,"&amp;").replace(/</g,"&lt;")}</p>`).join("");
   $("radio").scrollTop=1e9;}
 }catch(e){$("pill").textContent="sem conexão com o PC";$("pill").style.color="#ff3b30"}
 setTimeout(tick,1000);
}
tick();
</script></body></html>"""

COR_STATUS = {"conectando": "#ffd60a", "conectado": "#30d158", "ouvindo": "#0a84ff", "erro": "#ff3b30", "parado": "#5b6270"}


def ip_local():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))  # nao envia nada; so descobre a interface da rede local
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()


class PainelCelular:
    def __init__(self, painel, porta=8787):
        self.painel = painel          # funcao -> dict da Telemetria.painel()
        self.porta = porta
        self.radio = deque(maxlen=30)
        self.radio_n = 0
        self.status = ("parado", "")
        self.servidor = None

    def falar(self, texto, tag):
        if texto.startswith("[aviso]"):
            texto, tag = "AVISO: " + texto[7:].strip(), "aviso"
        elif texto.startswith("Você: "):
            tag = "voce"
        elif texto.startswith("Engenheiro: "):
            tag = "eng"
        if tag in ("voce", "eng", "aviso"):
            self.radio.append((texto, tag))
            self.radio_n += 1

    def iniciar(self, log=print):
        dono = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _enviar(self, corpo, tipo):
                self.send_response(200)
                self.send_header("Content-Type", tipo)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(corpo)))
                self.end_headers()
                self.wfile.write(corpo)

            def do_GET(self):
                if self.path.startswith("/painel.json"):
                    try:
                        p = dono.painel()
                    except Exception:
                        p = None
                    estado, texto = dono.status
                    corpo = json.dumps({"painel": p, "status": texto or estado, "status_cor": COR_STATUS.get(estado),
                                        "radio": list(dono.radio), "radio_n": dono.radio_n},
                                       ensure_ascii=False).encode("utf-8")
                    self._enviar(corpo, "application/json; charset=utf-8")
                elif self.path in ("/", "/index.html"):
                    self._enviar(PAGINA.encode("utf-8"), "text/html; charset=utf-8")
                else:
                    self.send_error(404)

        try:
            self.servidor = ThreadingHTTPServer(("0.0.0.0", self.porta), H)
        except OSError as e:
            log(f"Painel do celular nao abriu na porta {self.porta}: {e}")
            return None
        threading.Thread(target=self.servidor.serve_forever, daemon=True).start()
        url = f"http://{ip_local()}:{self.porta}"
        log(f"Painel no celular: abra {url} no navegador do celular (mesmo Wi-Fi).")
        return url
