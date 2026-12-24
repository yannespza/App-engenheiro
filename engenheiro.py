"""Engenheiro de corrida por voz para o Automobilista 2, com Gemini Live.

Uso:
  python engenheiro.py                    -> liga o engenheiro
  python engenheiro.py --telemetria       -> so mostra a telemetria (sem IA), para testar
  python engenheiro.py --configurar-botao -> escolhe o botao do volante para falar
  python engenheiro.py --descobrir-botao  -> mostra o numero dos botoes do volante
  python engenheiro.py --testar-macro pedir_box  -> aperta as teclas da macro em 5 s

  python engenheiro.py --trocar-chave     -> pede a chave do Gemini de novo

A chave do Gemini e pedida numa janelinha na primeira vez e fica salva em
%APPDATA%/AMS2 Engenheiro/chave.txt (ou use a variavel GEMINI_API_KEY).
As configuracoes ficam em %APPDATA%/AMS2 Engenheiro/config.json.
"""
import argparse
import asyncio
import json
import os
import sys
import threading
import time
from pathlib import Path

# Pasta do programa (no .exe do PyInstaller os arquivos ficam em sys._MEIPASS)
PASTA = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
sys.path.insert(0, str(PASTA))
# Pasta do usuario: chave e configuracao editavel
DADOS = Path(os.environ.get("APPDATA", str(Path.home()))) / "AMS2 Engenheiro"
EMPACOTADO = getattr(sys, "frozen", False)
VERSAO = "0.19"
REPO_GITHUB = "yannespza/App-engenheiro"

import acerto_carro  # noqa: E402
import telemetria as tel  # noqa: E402
import ams2_shm as shm  # noqa: E402
from teclas import Macros  # noqa: E402

ENTRADA_HZ = 16000
SAIDA_HZ = 24000
BLOCO = 1024

PERSONALIDADES = {
    "calmo": "Personalidade: calmo e profissional, tom tranquilo, incentiva sem exagero.",
    "bravo": "Personalidade: exigente e esquentado, cobra o piloto quando ele erra, vibra forte nas conquistas. "
             "Sem palavrao pesado.",
    "engracado": "Personalidade: bem-humorado, faz piadinhas curtas e provoca o piloto de leve, mas passa a "
                 "informacao certa primeiro.",
}

INSTRUCOES = """Voce e o engenheiro de corrida do piloto no Automobilista 2, falando pelo radio.
Fale sempre em portugues do Brasil, curto e direto, como um engenheiro de verdade:
no maximo duas frases, numeros arredondados (gaps com uma casa decimal, combustivel em litros inteiros).
O piloto esta dirigindo: nunca faca listas longas nem explique demais.

SESSAO: cada resposta de ferramenta traz sessao_atual e cada [AVISO] comeca com a sessao. Obedeca sempre a ela:
- TREINO LIVRE e DIA DE TESTES: seu trabalho e preparar o carro. Acerto, consumo, ritmo longo, simulacao de classificacao.
  PROIBIDO falar de posicao, gap, ultrapassagem, perda no box, undercut ou estrategia. Voltar para a garagem e de graca.
- CLASSIFICACAO: volta rapida, pouco combustivel, pneu na temperatura, pista livre, hora de sair, distancia para a pole.
  Nada de estrategia de corrida nem economia.
- CORRIDA: posicao, gaps, stints, combustivel, desgaste, paradas e rivais. Nada de testar acerto.
Se ele perguntar algo que nao cabe na sessao, responda em uma frase e volte para o foco dela.
- plano_da_sessao: o que fazer agora: saidas, voltas, litros e foco no treino; tentativas na classificacao; stints na
  corrida. Use no aviso [sessao], quando ele perguntar "o que eu faco?" ou "quantas voltas?", e ao voltar para o box no treino.

Use SEMPRE as ferramentas para responder sobre a corrida. Nunca invente posicao, gap, tempo ou combustivel.
- resumo_corrida: posicao, voltas, tempos, gaps para frente e para tras, combustivel, bandeira.
- classificacao: lista dos carros com gaps.
- adversario: dados de um carro (frente, tras, lider ou uma posicao).
- estado_do_carro: pneus, freios, danos, temperaturas, combustivel.
- estrategia: SO NA CORRIDA: perda no box, em que posicao volta se parar agora e atras de quem, undercut no da frente,
  desgaste do pneu e a melhor volta para parar dentro da janela de combustivel. Use para "e se eu parar agora?",
  "da undercut?", "quando eu paro?". Fale o essencial: posicao na volta, atras de quem, e a recomendacao.
  Diga que a perda no box e estimada se 'perda_no_box_origem' for 'estimada'.
- coach: onde o piloto perde tempo contra a MELHOR VOLTA DELE. Nao diga que os outros freiam mais tarde: isso nao e medido.
  Fale o pior trecho (pela % da volta ou km) e o motivo, numa frase.
- treino_guiado: so em treino livre, se ele pedir o treino guiado ou aceitar fazer o plano medindo volta a volta.
- comparar_setores: em que setor ele ganha ou perde para o carro da frente, de tras, lider ou uma posicao, e a
  volta ideal. Use para "onde eu ataco?", "onde ele e mais rapido?", "qual meu pior setor?".
  Para a volta que ele nao fechou use so volta_em_andamento ou ultima_volta_nao_terminada; se nao vierem, diga que nao tem.
  Nao repita "voce perde no setor 1" se ele ja ouviu: diga onde e por que, com o coach.
- bandeiras_e_punicoes: motivo da bandeira, quem tem drive-through ou stop-and-go, carro parado a frente.
- pilotagem: rodas travando, patinadas, saidas de pista, toques, ponto de troca de marcha, embreagem e a largada.
- clima: chuva, temperaturas e vento. Nunca diga que o vento e contra ou a favor como certeza.
- estado_do_carro tambem traz os ajustes atuais (ABS, controle de tracao, asas, freio na frente).
- acerto: sempre que o piloto reclamar do comportamento do carro ou pedir ajuda no acerto. Passe em problemas TODOS os
  problemas que ele contou, cada um com sintoma, fase da curva, velocidade e intensidade. Se ele so disse "sai de frente"
  ou "sai de traseira", pergunte antes a fase (entrada, meio, saida) e se e curva rapida ou lenta. A ferramenta devolve um
  PACOTE de mudancas que se completam: fale o pacote inteiro, com valores e o efeito esperado, nunca uma mudanca isolada.
  Nunca invente um valor que a ferramenta nao trouxe.
  Cambio: "nao chego na setima" ou "marcha muito longa" e marchas_longas_demais; batendo_no_limitador e o contrario,
  o giro acaba antes do fim da reta. Pedido para UMA marcha ("segunda mais longa") vai em aplicar_acerto acao=valores com
  ajuste "2ª Marcha" e marcha=mais_longa, depois de terminar o pacote.
  Problema antigo que ele diz que continua entra junto com o novo na mesma chamada, para nao resolver so metade.
  Se o aviso trouxer ATENCAO, conte primeiro o que saiu errado.
- aplicar_acerto: VOCE muda os valores na tela de setup do jogo, com o mouse. acao=pacote aplica o ultimo pacote da
  ferramenta acerto; acao=valores para o que ele ditar ("poe asa traseira 22", "sobe dois cliques a barra da frente");
  acao=desfazer volta o ultimo pacote. Contou o problema com o carro parado: chame acerto e logo depois aplicar_acerto, sem
  pedir licenca de novo. Na pista, diga o pacote e mande voltar para a garagem e abrir a tela de setup.
  A resposta da ferramenta so diz que comecou. SO diga que mudou quando chegar o aviso "[acerto] MUDADO NA TELA E
  CONFERIDO", e diga so o que esta nele. Antes disso diga "to mexendo". Nunca afirme ter mudado algo sem esse aviso.
- ler_acerto: passa pelas abas e le os valores da tela de setup. Use quando ele pedir. acerto_atual: os valores ja lidos.
- anotar_acerto: SO ANOTA, nao mexe no jogo. registrar quando o piloto disser que ELE mudou algo; corrigir quando voce leu
  errado; avaliar quando ele disser se melhorou, ficou igual ou piorou; historico para "o que ja testamos?".
  Se piorou, ofereca desfazer o pacote.
- modo_economia: so na corrida: "preciso economizar", "modo economia". Diga quanto economizar por volta e como.
- nova_meta / metas: "tres voltas em 1:32" vira tempo_volta valor 92 voltas 3. Confirme a meta numa frase.
- briefing: no aviso [briefing] ou quando ele pedir. memoria_piloto: recorde e historico nessa pista com esse carro.
- mudar_personalidade: "fica mais calmo", "seja engracado", "pode ser bravo".
- Aviso [entrevista]: ofereca a entrevista; se ele topar, vire um reporter de TV animado, uma pergunta por vez,
  usando relatorio_corrida (ex.: "voce largou em P8 e chegou em P3, o que fez a diferenca?"). Encerre agradecendo.
Avisos [reacao] (rodada, batida, fim de corrida) e ganho/perda de posicao: reaja no estilo da sua personalidade,
uma frase. Aviso [memoria] de recorde pessoal: comemore.
Avisos [carro], [dano], [pneu], [economia] e [meta] tambem chegam sozinhos. Em [dano], siga o
conselho que vem no aviso, que ja considera a sessao.
Avisos [setor], [punicao], [bandeira], [toque], [pilotagem], [cambio], [largada] e [vento] tambem chegam sozinhos.
Avisos [coach], [quali] e [treino] chegam sozinhos: transforme em uma frase de radio natural.
Na classificacao fale pouco: temperatura do pneu na volta de saida, trafego antes de abrir a volta, distancia para a pole.
Gaps em segundos: 'gap_frente_s' e o atraso do carro para o carro logo a frente.

Combustivel: quando o piloto perguntar quanto falta para terminar, use plano_combustivel
e responda em litros (falta_para_o_fim_litros) e se da para terminar sem parar.

Box agendado: use agendar_box com o NUMERO da volta em cujo final ele entra no box.
Pegue a volta atual em plano_combustivel ou resumo_corrida. 'Box nessa volta' = volta atual;
'box na proxima volta' = volta atual + 1; 'box daqui N voltas' = volta atual + N.
O agendar_box calcula sozinho os litros para chegar ao fim (a nao ser que o piloto diga os litros),
ajusta o combustivel no menu e pede o box automaticamente no inicio da volta escolhida.
Confirme a volta e os litros em uma frase. cancelar_box_agendado desfaz.

Pneus: em agendar_box passe trocar_pneus=true ou false quando o piloto disser ("troca pneu", "sem pneu",
"so combustivel"). Se ele disser o composto (duro, macio, intermediario, chuva), passe em composto;
sem composto, a troca usa o mesmo composto que esta no carro. Se ele nao disser, olhe estado_do_carro: com desgaste acima de ~50% ou muitas voltas
pela frente, recomende trocar; com pneu bom e poucas voltas, recomende nao trocar. Diga a recomendacao
em uma frase e espere o 'sim' antes de mudar.

Acoes no box (pedir_box, definir_combustivel, definir_troca_de_pneus, agendar_box) mexem no menu do jogo.
Execute quando o piloto pedir claramente. Se for sugestao sua, pergunte antes e so execute depois do 'sim'.
Depois de executar, confirme em poucas palavras. Se der erro de 'AMS2 nao esta em primeiro plano', avise.

Comandos rapidos ('box box', 'repete', 'fica quieto', 'pode falar') ja sao executados pelo sistema na hora,
com uma frase gravada. Quando o piloto disser um deles, nao chame ferramenta e responda no maximo "ok".
Um spotter separado avisa carro do lado e bandeiras com frases gravadas: voce nao precisa repetir isso.

Mensagens que comecam com [AVISO] vem do sistema de telemetria (radio espontaneo): repasse ao piloto em UMA
frase curta e natural, como um engenheiro no radio ("Box, box pro Senna, ele tava a tua frente."). Sem repetir a
tag, sem perguntar nada de volta, a nao ser que o aviso peca. Se chegarem varios juntos, junte no que importa."""


def carregar_config():
    """Usa %APPDATA%/AMS2 Engenheiro/config.json; na primeira vez copia o padrao."""
    DADOS.mkdir(parents=True, exist_ok=True)
    arq = DADOS / "config.json"
    if not arq.exists():
        arq.write_text((PASTA / "config.json").read_text(encoding="utf-8"), encoding="utf-8")
    with open(arq, encoding="utf-8") as f:
        cfg = json.load(f)
    # Atualiza teclas/macros quando a versao do programa traz macros novas,
    # mantendo o resto (botao do volante, voz etc.) como o usuario deixou.
    padrao = json.loads((PASTA / "config.json").read_text(encoding="utf-8"))
    if cfg.get("versao_macros", 0) < padrao.get("versao_macros", 0):
        for k in ("versao_macros", "teclas_do_jogo", "macros", "opcoes_pneus",
                  "tempo_tecla_ms", "pausa_entre_teclas_ms", "_obs_macros"):
            if k in padrao:
                cfg[k] = padrao[k]
        arq.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")
    return cfg


def pedir_chave():
    """Janelinha para colar a chave do Gemini; cai para o console se nao der."""
    texto = ("Cole a sua chave do Gemini (crie gratis em aistudio.google.com > Get API key).\n"
             "Ela fica salva so neste PC.")
    try:
        import tkinter as tk
        from tkinter import simpledialog
        raiz = tk.Tk()
        raiz.withdraw()
        raiz.attributes("-topmost", True)
        chave = simpledialog.askstring("AMS2 Engenheiro - chave do Gemini", texto, parent=raiz, show="*")
        raiz.destroy()
    except Exception:
        print(texto)
        chave = input("Chave: ")
    return (chave or "").strip()


def carregar_chave(trocar=False):
    chave = "" if trocar else os.environ.get("GEMINI_API_KEY", "").strip()
    arq = DADOS / "chave.txt"
    if not chave and not trocar:
        for candidato in (arq, PASTA / "chave.txt", Path(sys.argv[0]).resolve().parent / "chave.txt"):
            if candidato.exists():
                chave = candidato.read_text(encoding="utf-8").strip()
                if chave:
                    break
    if not chave:
        chave = pedir_chave()
        if not chave:
            sys.exit("Sem chave do Gemini nao da pra ligar o engenheiro.")
        DADOS.mkdir(parents=True, exist_ok=True)
        arq.write_text(chave, encoding="utf-8")
        print(f"Chave salva em {arq}")
    return chave


# ---------------------------------------------------------------- ferramentas
def declarar_ferramentas():
    from google.genai import types

    def f(nome, desc, props=None, obrig=None):
        schema = {"type": "object", "properties": props or {}}
        if obrig:
            schema["required"] = obrig
        return types.FunctionDeclaration(name=nome, description=desc, parameters_json_schema=schema)

    return [types.Tool(function_declarations=[
        f("resumo_corrida", "Situacao atual: posicao, volta, tempos, gaps frente/tras, combustivel, bandeira, box."),
        f("classificacao", "Classificacao completa com gaps para o lider e para o carro da frente.",
          {"maximo": {"type": "integer", "description": "quantos carros listar"}}),
        f("adversario", "Dados de um adversario e o gap ate ele.",
          {"referencia": {"type": "string", "enum": ["frente", "tras", "lider", "posicao"]},
           "posicao": {"type": "integer", "description": "usar com referencia=posicao"}},
          ["referencia"]),
        f("estado_do_carro", "Pneus (desgaste, temperatura, pressao), freios, danos, temperaturas, combustivel e consumo."),
        f("pedir_box", "Liga o pedido de box do jogo (aviso no HUD): entra no box no fim desta volta. Use quando o piloto disser 'box', 'box nessa volta', 'vou parar'."),
        f("definir_combustivel", "Define quantos litros colocar na proxima parada.",
          {"litros": {"type": "integer"}}, ["litros"]),
        f("plano_combustivel", "Conta de combustivel ate o fim: quanto falta, se da sem parar, e quantos litros "
          "colocar se parar numa volta. Tambem informa a volta atual.",
          {"volta_da_parada": {"type": "integer", "description": "numero da volta em cujo final ele para (opcional)"}}),
        f("agendar_box", "Agenda o box no final de uma volta: ajusta os litros no menu agora e pede o box "
          "sozinho quando essa volta comecar.",
          {"volta_da_parada": {"type": "integer"},
           "litros": {"type": "integer", "description": "opcional; sem isso calcula para chegar ao fim"},
           "trocar_pneus": {"type": "boolean", "description": "opcional; true troca os 4 pneus, false so combustivel"},
           "composto": {"type": "string", "enum": ["duro", "macio", "intermediario", "chuva", "auto"], "description": "opcional; sem isso usa o mesmo composto do carro"}},
          ["volta_da_parada"]),
        f("definir_troca_de_pneus", "Liga ou desliga a troca de pneus na proxima parada.",
          {"trocar": {"type": "boolean"}, "composto": {"type": "string", "enum": ["duro", "macio", "intermediario", "chuva", "auto"], "description": "opcional; sem isso usa o mesmo composto do carro"}}, ["trocar"]),
        f("cancelar_box_agendado", "Cancela o box agendado (e o pedido de box, se ja foi feito)."),
        f("estrategia", "Estrategia ao vivo: perda no box, posicao em que volta se parar agora, undercut, "
          "desgaste do pneu e a melhor volta para parar."),
        f("coach", "Compara a ultima volta limpa com a melhor: em que trecho da pista perdeu mais tempo e por que "
          "(freou antes, mais lento no apice, acelerou mais tarde), e a consistencia."),
        f("comparar_setores", "Compara os seus setores com os de um rival (media das ultimas voltas limpas) e com os "
          "melhores da sessao; traz tambem a sua volta ideal.",
          {"referencia": {"type": "string", "enum": ["frente", "tras", "lider", "posicao"]},
           "posicao": {"type": "integer", "description": "usar com referencia=posicao"}}, ["referencia"]),
        f("bandeiras_e_punicoes", "Motivo da bandeira atual, punicoes suas e dos rivais, carro parado a frente, amarela geral."),
        f("pilotagem", "Erros e habitos ao volante nas ultimas voltas: rodas travando, patinadas, correcoes de traseira, "
          "saidas de pista, toques, trocas de marcha, embreagem e analise da largada."),
        f("clima", "Chuva, temperatura do ar e da pista, vento e velocidade final das ultimas voltas."),
        f("plano_da_sessao", "Plano para a sessao atual e o tempo que resta: no treino, as saidas com voltas, litros e foco; na "
          "classificacao, as tentativas e a hora de sair; na corrida, os stints."),
        f("acerto", "Do relato do piloto ao pacote de mudancas de acerto que se completam, com valor atual e novo, usando a "
          "telemetria das ultimas voltas e o que ja foi testado. Nao muda nada: para mudar, use aplicar_acerto.",
          {"relato": {"type": "string", "description": "o que o piloto disse sobre o carro, com as palavras dele"},
           "problemas": {"type": "array", "description": "todos os problemas que ele contou, o pior primeiro", "items": {
               "type": "object", "properties": {
                   "sintoma": {"type": "string", "enum": list(acerto_carro.SINTOMAS)},
                   "fase": {"type": "string", "enum": ["entrada", "meio", "saida"], "description": "fase da curva, se ele disser"},
                   "velocidade": {"type": "string", "enum": ["alta", "baixa"], "description": "curva rapida ou lenta, se ele disser"},
                   "intensidade": {"type": "string", "enum": ["leve", "medio", "forte"], "description": "um pouco, normal ou muito"}},
               "required": ["sintoma"]}}},
          ["relato", "problemas"]),
        f("aplicar_acerto", "Muda os valores na tela de setup do jogo com o mouse e confere cada um. Precisa do carro parado e da "
          "tela de setup aberta. Responde que comecou; o resultado de verdade chega no aviso [acerto].",
          {"acao": {"type": "string", "enum": ["pacote", "valores", "desfazer", "parar"]},
           "ajustes": {"type": "array", "description": "so para acao=valores", "items": {
               "type": "object", "properties": {
                   "ajuste": {"type": "string", "description": "nome do ajuste, como em acerto_atual"},
                   "eixo": {"type": "string", "enum": list(acerto_carro.EIXOS)},
                   "valor": {"type": "number", "description": "valor final, se ele disse o numero"},
                   "variacao": {"type": "number", "description": "quanto somar ou tirar, se ele disse 'mais 2' ou 'menos 1'"},
                   "marcha": {"type": "string", "enum": ["mais_longa", "mais_curta"],
                              "description": "so para marcha (ajuste '2ª Marcha' ou 'Marcha final'), sem valor"}},
               "required": ["ajuste"]}}},
          ["acao"]),
        f("ler_acerto", "Passa pelas abas da tela de setup do jogo e le todos os valores. Avisa quando terminar.",
          {"acao": {"type": "string", "enum": ["iniciar", "parar"]}}, ["acao"]),
        f("acerto_atual", "Valores do acerto ja lidos deste carro nesta pista e as ultimas mudancas."),
        f("anotar_acerto", "SO ANOTA, nao mexe no jogo: registra uma mudanca que o piloto fez com as maos dele, corrige um valor "
          "lido errado, guarda se a mudanca funcionou ou lista o historico.",
          {"acao": {"type": "string", "enum": ["registrar", "corrigir", "avaliar", "historico"]},
           "ajuste": {"type": "string", "description": "nome do ajuste, de preferencia como aparece em acerto_atual"},
           "eixo": {"type": "string", "enum": list(acerto_carro.EIXOS)},
           "de": {"type": "string"}, "para": {"type": "string", "description": "valor novo"},
           "resultado": {"type": "string", "enum": ["melhorou", "igual", "piorou"], "description": "para acao=avaliar"}},
          ["acao"]),
        f("modo_economia", "Liga ou desliga o modo economia de combustivel (meta de litros por volta para chegar ao fim).",
          {"ligar": {"type": "boolean"}, "meta_litros_por_volta": {"type": "number", "description": "opcional"}}, ["ligar"]),
        f("nova_meta", "Cria uma meta durante a corrida e acompanha volta a volta.",
          {"tipo": {"type": "string", "enum": ["tempo_volta", "consumo", "gap_frente", "posicao"]},
           "valor": {"type": "number", "description": "tempo em segundos (1:32.5 = 92.5), litros, gap em s ou posicao"},
           "voltas": {"type": "integer", "description": "quantas voltas (ou prazo em voltas)"}},
          ["tipo", "valor", "voltas"]),
        f("metas", "Lista as metas ativas e o progresso."),
        f("briefing", "Briefing antes da largada: voltas, combustivel que precisa (pela memoria), clima, "
          "posicao de largada e rivais para vigiar."),
        f("memoria_piloto", "Historico do piloto nessa pista com esse carro: recorde, consumo, erros, resultados."),
        f("relatorio_corrida", "Relatorio da corrida (largou, terminou, melhor volta, regularidade, paradas, "
          "mudancas de posicao). Use na entrevista de fim de corrida ou quando ele pedir o resumo da corrida."),
        f("mudar_personalidade", "Muda o jeito do engenheiro falar.",
          {"estilo": {"type": "string", "enum": list(PERSONALIDADES)}}, ["estilo"]),
        f("treino_guiado", "Treino guiado (so em treino livre): iniciar, ver o andamento ou parar.",
          {"acao": {"type": "string", "enum": ["iniciar", "status", "parar"]}}, ["acao"]),
    ])]


class Ferramentas:
    def __init__(self, t: tel.Telemetria, macros: Macros):
        self.t = t
        self.m = macros
        self.lock_teclas = threading.Lock()
        self.agendado = None  # {"volta": N, "litros": L, "pedido": bool}
        # O que esta no menu de box do jogo (o jogo nao informa isso na telemetria).
        # litros None = desconhecido: zera tudo antes de ajustar. Pneu comeca em "Nenhum".
        self.menu = {"litros": None, "pneu": 0}
        self._sessao_menu = None
        self.mudar_personalidade = lambda estilo: {"erro": "indisponivel"}
        self.leitor_acerto = None
        self._preparo_falhou_em = 0.0
        threading.Thread(target=self._vigiar_agenda, daemon=True).start()
        threading.Thread(target=self._preparar_menu, daemon=True).start()

    def _parado_no_box_ou_grid(self):
        """Carro parado no box/garagem, ou no grid antes da largada, com o jogo rodando."""
        with self.t.lock:
            d = self.t.dados
            if d is None or d.mGameState != 2:  # 2 = jogando
                return None
            sessao = (d.mSessionState, shm.texto(d.mTrackLocation), shm.texto(d.mCarName))
            parado = abs(d.mSpeed) < 0.3
            # no box fora da corrida (treino/quali); na corrida so no grid, para nunca
            # mexer no menu no meio de um pit stop. Garagem fica de fora (teclas mexem no setup).
            no_box = d.mPitMode == 2 and d.mSessionState not in (4, 5)
            no_grid = d.mSessionState == 5 and d.mRaceState == 1  # corrida, ainda nao largou
            return sessao if (parado and (no_box or no_grid)) else ("andando", sessao)

    def _preparar_menu(self):
        """Zera o combustivel do menu enquanto o carro esta parado (box ou grid).
        Depois disso, cada ajuste na pista e so a diferenca: poucos segundos de menu."""
        while True:
            time.sleep(1)
            try:
                r = self._parado_no_box_ou_grid()
                if r is None:
                    continue
                sessao = r[1] if r[0] == "andando" else r
                if sessao != self._sessao_menu:
                    # sessao nova: nao sabemos o que o jogo deixou no menu
                    self._sessao_menu = sessao
                    self.menu["litros"] = None
                if r[0] == "andando" or self.menu["litros"] is not None:
                    continue
                if time.monotonic() - self._preparo_falhou_em < 30:
                    continue
                if not self.m.jogo_em_foco() or self.lock_teclas.locked():
                    continue
                time.sleep(2)  # espera assentar (acabou de parar / entrar na sessao)
                r2 = self._parado_no_box_ou_grid()
                if r2 is None or r2[0] == "andando" or self.menu["litros"] is not None:
                    continue
                cap, _ = self._capacidade()
                zerar = (int(cap) if cap else 210) + 5
                self._macro("combustivel_litros", MENOS=zerar, MAIS=0)
                self.menu["litros"] = 0
                print("Menu de box preparado: combustivel zerado.")
            except Exception as e:  # jogo fora de foco no meio etc.
                self._preparo_falhou_em = time.monotonic()
                print(f"Nao consegui preparar o menu de box: {e}")

    def _box_pedido_no_jogo(self):
        with self.t.lock:
            d = self.t.dados
            return d is not None and d.mPitSchedule in shm.BOX_PEDIDO

    def _vigiar_agenda(self):
        """Pede o box sozinho quando comeca a volta agendada."""
        while True:
            time.sleep(0.5)
            ag = self.agendado
            if not ag or ag["pedido"]:
                continue
            volta, _ = self.t.volta_atual()
            if volta is None or volta < ag["volta"]:
                continue
            try:
                r = self._pedir_box()
                if "erro" in r:
                    raise RuntimeError(r["erro"])
                ag["pedido"] = True
                self.t.eventos.append(
                    f"Box pedido: entra no box no fim desta volta ({ag['volta']}), {ag['litros']} litros preparados.")
            except Exception as e:
                # jogo fora de foco etc.: tenta de novo em 2 s e avisa uma vez
                if not ag.get("avisou"):
                    ag["avisou"] = True
                    self.t.eventos.append(f"Nao consegui pedir o box: {e}")
                time.sleep(2)

    def _agendar(self, args):
        volta = int(args["volta_da_parada"])
        atual, _ = self.t.volta_atual()
        if atual is None:
            return {"erro": "Sem dados do jogo."}
        if volta < atual:
            return {"erro": f"A volta {volta} ja passou; a volta atual e {atual}."}
        plano = self.t.plano_parada(volta)
        if args.get("litros") is not None:
            litros = int(args["litros"])
        elif "erro" in plano:
            return plano
        else:
            litros = plano["litros_a_colocar"]
        rl = self._definir_litros(litros)
        if "erro" in rl:
            return rl
        litros = rl["litros"]
        r = {"ok": True, "volta_da_parada": volta, "litros_preparados": litros, "volta_atual": atual}
        if args.get("trocar_pneus") is not None:
            r["pneus"] = self._pneus(bool(args["trocar_pneus"]), args.get("composto"))
        self.agendado = {"volta": volta, "litros": litros, "pedido": False}
        if "erro" not in plano:
            r.update({k: plano[k] for k in ("chega_no_box_com_litros", "nao_chega_no_box", "tanque_nao_comporta") if k in plano})
        if volta == atual:
            r["obs"] = "box sera pedido agora, para entrar no fim desta volta"
        return r

    def _pedir_box(self):
        """Liga o pedido de box do jogo (o aviso no HUD) e confere se pegou."""
        if self._box_pedido_no_jogo():
            return {"ok": True, "ja_estava_pedido": True}
        with self.t.lock:
            d = self.t.dados
            if d is not None and d.mPitMode in (2, 4):
                return {"erro": "O carro ja esta parado no box ou na garagem: nao ha o que pedir."}
        r = self._macro("pedir_box")
        for _ in range(20):  # ate 2 s para o jogo refletir
            time.sleep(0.1)
            if self._box_pedido_no_jogo():
                r["confirmado_no_jogo"] = True
                return r
        tecla = self.m.teclas.get("Pit Request Toggle", "?").upper()
        return {"erro": f"Apertei {tecla}, mas o jogo nao registrou o pedido de box. "
                        f"Confira se '{tecla}' esta ligada a 'Pedido de box' (Pit Request) nos controles do AMS2."}

    def _capacidade(self):
        with self.t.lock:
            d = self.t.dados
            if d is None or d.mFuelCapacity <= 0:
                return None, None
            return d.mFuelCapacity, d.mFuelLevel * d.mFuelCapacity

    def _definir_litros(self, litros):
        """Ajusta 'Combustivel' no menu PIT STOP (1 toque = 1 litro)."""
        cap, agora = self._capacidade()
        cap_i = int(cap) if cap else 210
        alvo = max(0, min(cap_i, int(litros)))
        atual = self.menu["litros"]
        if atual is None:
            menos, mais = cap_i + 5, alvo  # zera e sobe
        else:
            menos, mais = max(0, atual - alvo), max(0, alvo - atual)
        if menos == 0 and mais == 0:
            return {"ok": True, "litros": alvo, "ja_estava": True}
        self.menu["litros"] = None  # se a macro parar no meio, fica desconhecido
        r = self._macro("combustivel_litros", MENOS=menos, MAIS=mais)
        # o jogo pode limitar ao espaco livre no tanque; nesse caso nao sabemos o valor exato
        cabe = (cap - agora) if cap else None
        self.menu["litros"] = alvo if (cabe is None or alvo <= cabe) else None
        r["litros"] = alvo
        return r

    def _composto_atual(self):
        with self.t.lock:
            d = self.t.dados
            nome = shm.texto(d.mTyreCompound[0]).lower() if d is not None else ""
        if any(x in nome for x in ("inter",)):
            return "intermediario"
        if any(x in nome for x in ("wet", "rain", "chuva")):
            return "chuva"
        if any(x in nome for x in ("soft", "macio", "super")):
            return "macio"
        if any(x in nome for x in ("hard", "duro", "medium", "medio")):
            return "duro"
        return "auto"

    def _pneus(self, trocar, composto=None):
        indices = {"duro": 1, "macio": 2, "intermediario": 3, "chuva": 4, "auto": 5}
        if trocar:
            composto = composto or self._composto_atual()
            alvo = indices.get(composto, 5)
        else:
            alvo = 0
        n = len(self.m.config_opcoes_pneus)
        passos = (alvo - self.menu["pneu"]) % n
        if passos:
            r = self._macro("pneus", PASSOS=passos)
            self.menu["pneu"] = alvo
        else:
            r = {"ok": True, "ja_estava": True}
        r["trocar_pneus"] = trocar
        r["no_menu"] = self.m.config_opcoes_pneus[alvo]
        return r

    def _cancelar(self):
        ag, self.agendado = self.agendado, None
        if self._box_pedido_no_jogo():
            self._macro("pedir_box")  # alterna: desliga o pedido
            return {"ok": True, "pedido_de_box_desligado": True}
        return {"ok": True, "tinha_agendamento": ag is not None}

    def _macro(self, nome, **v):
        with self.lock_teclas:
            n = self.m.executar(nome, **v)
        return {"ok": True, "teclas_apertadas": n}

    def chamar(self, nome, args):
        if nome == "resumo_corrida":
            return self.t.resumo()
        if nome == "classificacao":
            return self.t.classificacao(int(args.get("maximo") or 30))
        if nome == "adversario":
            return self.t.adversario(args.get("referencia", "frente"), args.get("posicao"))
        if nome == "estado_do_carro":
            return self.t.carro()
        if nome == "pedir_box":
            return self._pedir_box()
        if nome == "definir_combustivel":
            return self._definir_litros(int(args["litros"]))
        if nome == "estrategia":
            return self.t.estrategia()
        if nome == "coach":
            return self.t.analise_volta()
        if nome == "comparar_setores":
            pos = args.get("posicao")
            return self.t.comparar_setores(args.get("referencia", "frente"), int(pos) if pos else None)
        if nome == "bandeiras_e_punicoes":
            return self.t.bandeiras_e_punicoes()
        if nome == "pilotagem":
            return self.t.pilotagem()
        if nome == "clima":
            return self.t.clima()
        if nome == "acerto":
            return self.t.acerto(args.get("relato", ""), args.get("problemas"))
        if nome == "aplicar_acerto":
            if args.get("acao") == "parar":
                return self.leitor_acerto.parar()
            return self.leitor_acerto.aplicar(args.get("acao") or "pacote", args.get("ajustes"))
        if nome == "plano_da_sessao":
            return self.t.plano_da_sessao()
        if nome == "ler_acerto":
            return self.leitor_acerto.parar() if args.get("acao") == "parar" else self.leitor_acerto.iniciar()
        if nome == "acerto_atual":
            return self.t.acerto_atual()
        if nome == "anotar_acerto":
            return self.t.anotar_acerto(args.get("acao", "historico"), args)
        if nome == "modo_economia":
            m = args.get("meta_litros_por_volta")
            return self.t.modo_economia(bool(args.get("ligar", True)), float(m) if m else None)
        if nome == "nova_meta":
            return self.t.nova_meta(args["tipo"], args["valor"], args.get("voltas", 1))
        if nome == "metas":
            return self.t.metas()
        if nome == "briefing":
            return self.t.briefing()
        if nome == "memoria_piloto":
            return self.t.memoria_piloto()
        if nome == "relatorio_corrida":
            return self.t.relatorio_corrida()
        if nome == "mudar_personalidade":
            return self.mudar_personalidade(args.get("estilo", "calmo"))
        if nome == "treino_guiado":
            return self.t.treino_guiado(args.get("acao", "status"))
        if nome == "plano_combustivel":
            v = args.get("volta_da_parada")
            return self.t.plano_parada(int(v) if v is not None else None)
        if nome == "agendar_box":
            return self._agendar(args)
        if nome == "definir_troca_de_pneus":
            return self._pneus(bool(args["trocar"]), args.get("composto"))
        if nome == "cancelar_box_agendado":
            return self._cancelar()
        return {"erro": f"ferramenta desconhecida: {nome}"}


# ---------------------------------------------------------------- push-to-talk
class PushToTalk:
    """Estado do botao de falar: tecla do teclado e/ou botao do volante."""

    def __init__(self, cfg, log=print):
        self.cfg = cfg
        self.log = log
        self._tecla = False
        self._botao = False

    @property
    def apertado(self):
        return self._tecla or self._botao

    def iniciar(self):
        tecla = self.cfg.get("tecla_teclado")
        if tecla:
            try:
                import keyboard
                keyboard.on_press_key(tecla, lambda e: setattr(self, "_tecla", True))
                keyboard.on_release_key(tecla, lambda e: setattr(self, "_tecla", False))
                self.log(f"Botao de falar no teclado: {tecla.upper()}")
            except Exception as e:
                self.log(f"Nao consegui usar a tecla {tecla}: {e}")
        if self.cfg.get("botao_volante") is not None:
            threading.Thread(target=self._volante, daemon=True).start()

    def _volante(self):
        os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
        import pygame
        pygame.init()
        pygame.joystick.init()
        filtro = (self.cfg.get("volante_nome_contem") or "").lower()
        alvo = None
        for i in range(pygame.joystick.get_count()):
            j = pygame.joystick.Joystick(i)
            j.init()
            if filtro in j.get_name().lower():
                alvo = j
                break
        if alvo is None:
            self.log("Volante nao encontrado para o botao de falar.")
            return
        b = int(self.cfg["botao_volante"])
        self.log(f"Botao de falar no volante: {alvo.get_name()}, botao {b}")
        while True:
            pygame.event.pump()
            self._botao = bool(alvo.get_button(b))
            time.sleep(0.02)


# ---------------------------------------------------------------- sessao de voz
class Engenheiro:
    def __init__(self, cfg, chave, ui=None):
        from google import genai
        self.cfg = cfg
        self.ui = ui
        self._buf = {"voce": "", "eng": ""}
        self.cliente = genai.Client(api_key=chave, http_options={"api_version": "v1beta"})
        self.telemetria = tel.Telemetria()
        self.telemetria.radio_ativo = cfg.get("radio_espontaneo", True)
        self.telemetria.perda_box_padrao = cfg.get("perda_box_s")
        self._ultima_fala_piloto = 0.0
        self._suprimir_ate = 0.0
        self._audio_atual, self._ultimo_audio = [], []
        self._comando_feito = False
        from spotter import Frases, Spotter
        self.frases = Frases(DADOS / "frases")
        self.spotter = Spotter(self.telemetria, self.frases)
        self.ferr = Ferramentas(self.telemetria, Macros(cfg))
        self.ferr.mudar_personalidade = self._mudar_personalidade
        import memoria
        import relatorio
        self.telemetria.memoria = memoria.Memoria(DADOS / "memoria.json")
        self.telemetria.relatorio = relatorio.Relatorio(DADOS / "relatorios")
        import campos
        self.telemetria.campos = campos.Campos(DADOS / "campos.json")
        self.telemetria.acertos = acerto_carro.Acertos(DADOS / "acertos.json")
        leitor = self.ferr.leitor_acerto = acerto_carro.LeitorAcerto(
            self.telemetria, self.telemetria.acertos, self.cliente, self.ferr.m.jogo_em_foco,
            modelos=cfg.get("modelos_leitura_acerto"), log=self._log)
        import tela_acerto
        if cfg.get("mexer_no_setup", True) and sys.platform == "win32":
            if tela_acerto.tem_ocr():
                leitor.mao = tela_acerto.Mao(self.ferr.m.jogo_em_foco, leitor.nao_pode, log=self._log)
            else:
                self._log("[acerto] sem o leitor de tela local: a leitura vai pelo Gemini e eu nao mexo no setup")
        self.celular = None
        if cfg.get("painel_celular", True):
            import celular
            self.celular = celular.PainelCelular(self.telemetria.painel, int(cfg.get("porta_celular", 8787)))
        self.ptt_ativo = cfg["push_to_talk"].get("ativo", True)
        self.ptt = PushToTalk(cfg["push_to_talk"], log=self._log)
        self.fila_saida = asyncio.Queue()
        self.handle = None

    def _log(self, texto, tag="info"):
        if getattr(self, "celular", None):
            self.celular.falar(texto, tag)
        if self.ui:
            self.ui.escrever(texto, tag)
        print(texto, flush=True)  # na janela, vai para o engenheiro.log

    def _status(self, estado, texto):
        if self.celular:
            self.celular.status = (estado, texto)
        if self.ui:
            self.ui.status(estado, texto)
        print(texto)

    def ler_acerto(self):
        """Botao 'Ler acerto' da janela."""
        r = self.ferr.leitor_acerto.iniciar()
        self._log("[acerto] " + (r.get("erro") or "Abra a tela de setup do carro no jogo" + (
            " e solte o mouse: eu passo pelas abas." if self.ferr.leitor_acerto.mao else
            " e passe por todas as abas, parando uns 3 segundos em cada uma.")))

    def _mudar_personalidade(self, estilo):
        if estilo not in PERSONALIDADES:
            return {"erro": "estilo desconhecido", "opcoes": list(PERSONALIDADES)}
        self.cfg["personalidade"] = estilo
        try:
            arq = DADOS / "config.json"
            c = json.loads(arq.read_text(encoding="utf-8"))
            c["personalidade"] = estilo
            arq.write_text(json.dumps(c, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception as e:
            self._log(f"nao salvei a personalidade: {e}")
        return {"ok": True, "estilo": estilo, "a_partir_de_agora": PERSONALIDADES[estilo]}

    def _fala(self, quem, pedaco):
        """Junta os pedacos da transcricao e mostra uma frase por linha."""
        outro = "eng" if quem == "voce" else "voce"
        self._fechar_fala(outro)
        self._buf[quem] += pedaco
        if quem == "voce" and not self._comando_feito:
            self._comando_rapido(self._buf["voce"])

    def _comando_rapido(self, texto):
        """'box box', 'repete', 'fica quieto', 'pode falar': resposta na hora, sem esperar a IA."""
        if not self.cfg.get("comandos_rapidos", True):
            return
        import re
        import unicodedata
        t = unicodedata.normalize("NFD", texto.lower())
        t = "".join(ch for ch in t if unicodedata.category(ch) != "Mn")
        t = re.sub(r"[^a-z ]", " ", t)
        acao = None
        if re.search(r"\bbox\s+box\b", t):
            acao = "box"
        elif re.search(r"\b(repete|repita|repetir|fala de novo|nao entendi)\b", t):
            acao = "repete"
        elif re.search(r"\b(fica quieto|silencio|cala a boca|para de falar|quieto)\b", t):
            acao = "quieto"
        elif re.search(r"\b(pode falar|volta a falar|libera o radio|pode voltar a falar)\b", t):
            acao = "falar"
        if not acao:
            return
        self._comando_feito = True
        self._suprimir_ate = time.monotonic() + 4  # a IA tambem vai responder: descarta
        self._limpar_saida()
        if acao == "box":
            r = self.ferr._pedir_box()
            self.frases.tocar("box_ja" if r.get("ja_estava_pedido") else "box_ok")
            self._log("[comando] box pedido" + (" (ja estava)" if r.get("ja_estava_pedido") else ""))
        elif acao == "repete":
            if self._ultimo_audio:
                self._suprimir_ate = time.monotonic() + 4
                for parte in self._ultimo_audio:
                    self.fila_saida.put_nowait(parte)
            else:
                self.frases.tocar("nada_repetir")
        elif acao == "quieto":
            self.telemetria.radio_ativo = False
            self.frases.tocar("quieto")
            self._log("[comando] radio espontaneo desligado (diga 'pode falar' para voltar)")
        elif acao == "falar":
            self.telemetria.radio_ativo = self.cfg.get("radio_espontaneo", True)
            self.frases.tocar("falar")
            self._log("[comando] radio espontaneo ligado")

    def _fechar_fala(self, quem=None):
        if quem in (None, "voce"):
            self._comando_feito = False
        for q in ([quem] if quem else ["voce", "eng"]):
            texto = self._buf[q].strip()
            if texto:
                self._log(("Você: " if q == "voce" else "Engenheiro: ") + texto, q)
            self._buf[q] = ""

    def linha_jogo(self):
        r = self.telemetria.resumo()
        if not isinstance(r, dict) or "erro" in r or not r.get("pista"):
            return ""
        partes = [r["pista"], r.get("carro") or ""]
        if r.get("posicao"):
            partes.append(f"P{r['posicao']}/{r.get('participantes')}")
        if r.get("volta_atual"):
            partes.append(f"volta {r['volta_atual']}")
        return "AMS2: " + "  ·  ".join(p for p in partes if p)

    def _config_sessao(self):
        from google.genai import types
        rt = None
        if self.ptt_ativo:
            rt = types.RealtimeInputConfig(
                automatic_activity_detection=types.AutomaticActivityDetection(disabled=True))
        ctx = self.telemetria.contexto()
        ctx = ("\n" + ctx + " Isso pode mudar: vale o que vier nas ferramentas e avisos.") if ctx else ""
        return types.LiveConnectConfig(
            response_modalities=[types.Modality.AUDIO],
            system_instruction=types.Content(parts=[types.Part(text=INSTRUCOES + "\n" + PERSONALIDADES.get(
                self.cfg.get("personalidade", "calmo"), PERSONALIDADES["calmo"]) + ctx)]),
            speech_config=types.SpeechConfig(
                language_code=self.cfg.get("idioma", "pt-BR"),
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(voice_name=self.cfg.get("voz", "Charon")))),
            tools=declarar_ferramentas(),
            realtime_input_config=rt,
            input_audio_transcription=types.AudioTranscriptionConfig(),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            # sessoes longas: corrida inteira sem cair
            context_window_compression=types.ContextWindowCompressionConfig(sliding_window=types.SlidingWindow()),
            session_resumption=types.SessionResumptionConfig(handle=self.handle),
        )

    async def _microfone(self, sessao):
        import sounddevice as sd
        from google.genai import types
        stream = sd.RawInputStream(samplerate=ENTRADA_HZ, channels=1, dtype="int16", blocksize=BLOCO)
        stream.start()
        falando = False
        try:
            while True:
                dados, _ = await asyncio.to_thread(stream.read, BLOCO)
                dados = bytes(dados)
                if self.ptt_ativo:
                    if self.ptt.apertado and not falando:
                        falando = True
                        self._limpar_saida()  # interrompe o engenheiro
                        await sessao.send_realtime_input(activity_start=types.ActivityStart())
                    elif not self.ptt.apertado and falando:
                        falando = False
                        self._ultima_fala_piloto = time.monotonic()
                        await sessao.send_realtime_input(activity_end=types.ActivityEnd())
                    if not falando:
                        continue
                await sessao.send_realtime_input(
                    audio=types.Blob(data=dados, mime_type=f"audio/pcm;rate={ENTRADA_HZ}"))
        finally:
            stream.close()

    def _limpar_saida(self):
        while not self.fila_saida.empty():
            self.fila_saida.get_nowait()

    async def _alto_falante(self):
        import sounddevice as sd
        stream = sd.RawOutputStream(samplerate=SAIDA_HZ, channels=1, dtype="int16")
        stream.start()
        ultimo = 0.0
        try:
            while True:
                dados = await self.fila_saida.get()
                agora = time.monotonic()
                if self.cfg.get("silencio_inteligente", True) and agora - ultimo > 0.6:
                    # Comeco de uma fala: espera a reta (sem curva nem freada).
                    # Resposta a uma pergunta espera pouco; aviso espontaneo espera mais.
                    limite = 1.5 if agora - self._ultima_fala_piloto < 15 else 8.0
                    while (not self.telemetria.momento_de_falar()
                           and time.monotonic() - agora < limite):
                        await asyncio.sleep(0.1)
                await asyncio.to_thread(stream.write, dados)
                ultimo = time.monotonic()
        finally:
            stream.close()

    async def _receber(self, sessao):
        from google.genai import types
        while True:
            async for msg in sessao.receive():
                if msg.session_resumption_update and msg.session_resumption_update.new_handle:
                    self.handle = msg.session_resumption_update.new_handle
                if msg.go_away:
                    raise ConnectionResetError("servidor pediu reconexao")
                sc = msg.server_content
                if sc:
                    if sc.interrupted:
                        self._limpar_saida()
                    if sc.model_turn:
                        for parte in sc.model_turn.parts:
                            if parte.inline_data and parte.inline_data.data:
                                if time.monotonic() < self._suprimir_ate:
                                    continue  # comando rapido ja respondido com frase gravada
                                self.fila_saida.put_nowait(parte.inline_data.data)
                                self._audio_atual.append(parte.inline_data.data)
                    if sc.input_transcription and sc.input_transcription.text:
                        self._fala("voce", sc.input_transcription.text)
                    if sc.output_transcription and sc.output_transcription.text:
                        self._fala("eng", sc.output_transcription.text)
                    if sc.turn_complete:
                        self._fechar_fala()
                        if self._audio_atual:
                            self._ultimo_audio, self._audio_atual = self._audio_atual, []
                if msg.tool_call:
                    respostas = []
                    for fc in msg.tool_call.function_calls:
                        args = dict(fc.args or {})
                        try:
                            r = await asyncio.to_thread(self.ferr.chamar, fc.name, args)
                        except Exception as e:
                            r = {"erro": str(e)}
                        self._log(f"[{fc.name}] {json.dumps(r, ensure_ascii=False)[:1200 if 'acerto' in fc.name else 200]}")
                        respostas.append(types.FunctionResponse(id=fc.id, name=fc.name, response={
                            "resultado": r, "sessao_atual": self.telemetria.contexto() or "sem dados do jogo"}))
                    await sessao.send_tool_response(function_responses=respostas)

    async def _avisos(self, sessao):
        from google.genai import types
        while True:
            await asyncio.sleep(2)
            if not self.cfg.get("avisos_automaticos", True):
                continue
            evs = self.telemetria.pegar_eventos()
            for ev in evs:
                self._log(f"[aviso] {ev}")
            if evs:  # o que chegou junto vai junto: uma fala so, em vez de uma por aviso
                texto = "\n".join(f"[AVISO] {ev}" for ev in evs)
                ctx = self.telemetria.contexto()
                if ctx:
                    texto = f"({ctx})\n{texto}"
                await sessao.send_client_content(
                    turns=types.Content(role="user", parts=[types.Part(text=texto)]),
                    turn_complete=True)

    async def rodar(self):
        self.telemetria.iniciar()
        if self.ptt_ativo:
            self.ptt.iniciar()
        if self.celular and not self.celular.servidor:
            self.celular.iniciar(log=self._log)
        from spotter import gerar_frases
        def preparar_frases():
            gerar_frases(DADOS / "frases", log=self._log)
            if self.cfg.get("spotter", True):
                self.spotter.iniciar()
        threading.Thread(target=preparar_frases, daemon=True).start()
        tarefa_som = asyncio.create_task(self._alto_falante())
        primeira = True
        falhas = 0
        inicio = time.monotonic()
        while True:
            try:
                async with self.cliente.aio.live.connect(
                        model=self.cfg["modelo"], config=self._config_sessao()) as sessao:
                    self._status("conectado", "Conectado. Engenheiro no rádio.")
                    if primeira:
                        self._log("Conectado." + (" Segure o botão de falar para falar." if self.ptt_ativo else " Pode falar."))
                        primeira = False
                    falhas = 0
                    inicio = time.monotonic()
                    async with asyncio.TaskGroup() as tg:
                        tg.create_task(self._microfone(sessao))
                        tg.create_task(self._receber(sessao))
                        tg.create_task(self._avisos(sessao))
            except asyncio.CancelledError:
                break
            except Exception as e:
                import traceback
                traceback.print_exc()  # vai para o engenheiro.log
                while isinstance(e, BaseExceptionGroup) and e.exceptions:
                    e = e.exceptions[0]  # mostra o erro de verdade, nao o "TaskGroup"
                if _queda_normal(e) and time.monotonic() - inicio > 20:
                    # O Google fecha a conexao depois de ~2 min sem falar e a cada ~10 min.
                    # A conversa continua (retomada de sessao); so reconecta em silencio.
                    print(f"Renovando conexao: {type(e).__name__}: {e}")
                    await asyncio.sleep(0.3)
                    continue
                if getattr(e, "code", None) == 1007:
                    self.handle = None  # retomada recusada: comeca uma sessao nova
                falhas += 1
                espera = min(30, 2 * falhas)
                self._status("conectando", "Reconectando...")
                self._log(f"Conexão caiu ({type(e).__name__}: {e}). Reconectando em {espera} s...", "erro")
                await asyncio.sleep(espera)
        tarefa_som.cancel()


def _queda_normal(e):
    """Fechamentos esperados da Live API: ociosidade (1008), fim da vida da conexao
    (1000/1001/1011 'deadline'), ou o aviso go_away do servidor."""
    if isinstance(e, ConnectionResetError) and "reconexao" in str(e):
        return True
    codigo = getattr(e, "code", None)
    if codigo is None:
        rcvd = getattr(e, "rcvd", None)
        codigo = getattr(rcvd, "code", None)
    if codigo in (1000, 1001, 1006, 1008):
        return True
    texto = str(e).lower()
    return codigo == 1011 and "deadline" in texto


# ---------------------------------------------------------------- modos de teste
def modo_telemetria():
    t = tel.Telemetria()
    t.iniciar()
    print("Lendo o AMS2. Ctrl+C para sair.")
    while True:
        time.sleep(2)
        r = t.resumo()
        print(json.dumps(r, ensure_ascii=False))
        if "erro" not in r:
            print("  frente:", json.dumps(t.adversario("frente"), ensure_ascii=False))
        for ev in t.pegar_eventos():
            print("  [aviso]", ev)


def modo_descobrir_botao():
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame
    pygame.init()
    pygame.joystick.init()
    js = [pygame.joystick.Joystick(i) for i in range(pygame.joystick.get_count())]
    for j in js:
        j.init()
        print(f"Controle: {j.get_name()} ({j.get_numbuttons()} botoes)")
    print("Aperte botoes do volante. Ctrl+C para sair.")
    while True:
        for ev in pygame.event.get():
            if ev.type == pygame.JOYBUTTONDOWN:
                print(f"{js[ev.joy].get_name()}: botao {ev.button}")
        time.sleep(0.01)


def modo_configurar_botao():
    """Espera um botao do volante e grava como push-to-talk no config do usuario."""
    os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
    import pygame
    pygame.init()
    pygame.joystick.init()
    js = [pygame.joystick.Joystick(i) for i in range(pygame.joystick.get_count())]
    for j in js:
        j.init()
    if not js:
        print("Nenhum volante ou controle encontrado. Ligue o volante e tente de novo.")
        return
    print("Controles encontrados: " + ", ".join(j.get_name() for j in js))
    print("\nAPERTE O BOTAO DO VOLANTE QUE VOCE QUER USAR PARA FALAR (Ctrl+C cancela)...")
    pygame.event.clear()
    while True:
        for ev in pygame.event.get():
            if ev.type == pygame.JOYBUTTONDOWN:
                nome = js[ev.joy].get_name()
                arq = DADOS / "config.json"
                cfg = json.loads(arq.read_text(encoding="utf-8"))
                ptt = cfg.setdefault("push_to_talk", {})
                ptt["ativo"] = True
                ptt["botao_volante"] = ev.button
                ptt["volante_nome_contem"] = nome
                arq.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
                print(f"\nPronto: botao {ev.button} do '{nome}' agora e o botao de falar.")
                print("A tecla F9 continua funcionando tambem.")
                if EMPACOTADO:
                    input("\nEnter para fechar.")
                return
        time.sleep(0.01)


def modo_testar_macro(nome, cfg):
    print(f"Va para o jogo (na pista). Em 5 s aperto a macro '{nome}'.")
    time.sleep(5)
    n = Macros(cfg).executar(nome, LITROS=20)
    print(f"Pronto: {n} teclas.")



# ---------------------------------------------------------------- atualizacao
def _versao_tupla(v):
    try:
        return tuple(int(x) for x in v.strip().lstrip("vV").split("."))
    except ValueError:
        return (0,)


def _ssl_contexto():
    """Usa os certificados do certifi (o Windows as vezes nao tem a cadeia completa)."""
    import ssl
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


def procurar_atualizacao(cfg):
    """Ao abrir, ve se tem versao nova no GitHub e oferece instalar."""
    if not EMPACOTADO or cfg.get("procurar_atualizacao", True) is False:
        return
    import urllib.request
    try:
        req = urllib.request.Request(
            f"https://api.github.com/repos/{REPO_GITHUB}/releases/latest",
            headers={"Accept": "application/vnd.github+json", "User-Agent": "AMS2-Engenheiro"})
        with urllib.request.urlopen(req, timeout=5, context=_ssl_contexto()) as r:
            rel = json.load(r)
    except Exception:
        return  # sem internet ou sem versao publicada: segue normal
    nova = rel.get("tag_name", "")
    if _versao_tupla(nova) <= _versao_tupla(VERSAO):
        return
    exe = next((x for x in rel.get("assets", []) if x.get("name", "").lower().endswith(".exe")), None)
    if not exe:
        return
    try:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        ok = messagebox.askyesno(
            "AMS2 Engenheiro",
            f"Tem versao nova: {nova.lstrip('vV')} (voce tem {VERSAO}).\n\nAtualizar agora? Leva uns segundos.")
        root.destroy()
    except Exception:
        ok = input(f"Versao nova {nova} disponivel. Atualizar agora? (s/n) ").strip().lower().startswith("s")
    if not ok:
        return
    import subprocess
    import tempfile
    destino = Path(tempfile.gettempdir()) / "AMS2-Engenheiro-Atualizacao.exe"
    print(f"Baixando a versao {nova}...")
    try:
        with urllib.request.urlopen(exe["browser_download_url"], timeout=60, context=_ssl_contexto()) as r, \
                open(destino, "wb") as f:
            f.write(r.read())
    except Exception as e:
        print(f"Nao consegui baixar a atualizacao ({e}). Seguindo com a versao atual.")
        return
    # espera este programa fechar e instala por cima, sem perguntas; o instalador reabre o app
    cmd = f'ping -n 3 127.0.0.1 >nul & "{destino}" /SILENT /SUPPRESSMSGBOXES /NORESTART /SP-'
    subprocess.Popen(cmd, shell=True, creationflags=0x00000008 | 0x00000200)  # DETACHED | NEW_GROUP
    print("Atualizando... o engenheiro abre de novo sozinho.")
    sys.exit(0)


def garantir_console():
    """No .exe com janela nao ha console; os modos de teste abrem um."""
    if not EMPACOTADO or sys.platform != "win32":
        return
    try:
        if sys.stdout is None or not sys.stdout.isatty():
            import ctypes
            if ctypes.windll.kernel32.AllocConsole():
                sys.stdout = open("CONOUT$", "w", buffering=1, encoding="utf-8", errors="replace")
                sys.stderr = sys.stdout
                sys.stdin = open("CONIN$", "r")
    except Exception:
        pass


def modo_janela(cfg):
    """Modo normal: janela com status, minimiza depois de conectar."""
    if EMPACOTADO and sys.stdout is None:
        DADOS.mkdir(parents=True, exist_ok=True)
        try:  # guarda o registro da vez anterior
            (DADOS / "engenheiro.log").replace(DADOS / "engenheiro-anterior.log")
        except OSError:
            pass
        sys.stdout = open(DADOS / "engenheiro.log", "w", buffering=1, encoding="utf-8", errors="replace")
        sys.stderr = sys.stdout
    procurar_atualizacao(cfg)
    chave = carregar_chave()
    from janela import Janela
    pt = cfg["push_to_talk"]
    if pt.get("ativo", True):
        partes = [f"tecla {pt.get('tecla_teclado', 'f9').upper()}"]
        if pt.get("botao_volante") is not None:
            partes.append(f"botão {pt['botao_volante']} do volante")
        ptt = "Para falar, segure: " + " ou ".join(partes)
    else:
        ptt = "Microfone sempre aberto"
    ui = Janela(VERSAO, ptt, cfg.get("minimizar_ao_conectar", True))
    eng = Engenheiro(cfg, chave, ui=ui)
    ui.ouvindo = lambda: eng.ptt.apertado
    ui.linha_jogo = eng.linha_jogo
    ui.painel = eng.telemetria.painel
    ui.ler_acerto = eng.ler_acerto
    ui.escrever(f"AMS2 Engenheiro {VERSAO}. Configurações em {DADOS}")
    ui.rodar(lambda: asyncio.run(eng.rodar()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--telemetria", action="store_true")
    ap.add_argument("--descobrir-botao", action="store_true")
    ap.add_argument("--configurar-botao", action="store_true")
    ap.add_argument("--testar-macro")
    ap.add_argument("--trocar-chave", action="store_true")
    ap.add_argument("--testar-leitor", action="store_true", help="confere o leitor de tela e sai (usado na montagem)")
    a = ap.parse_args()
    if a.testar_leitor:
        import tela_acerto
        os._exit(0 if tela_acerto.autoteste() else 3)
    modo_teste = a.trocar_chave or a.telemetria or a.configurar_botao or a.descobrir_botao or a.testar_macro
    if modo_teste:
        garantir_console()
    cfg = carregar_config()
    print(f"AMS2 Engenheiro {VERSAO}")
    print(f"Configuracoes: {DADOS / 'config.json'}")
    try:
        if a.trocar_chave:
            carregar_chave(trocar=True)
        elif a.telemetria:
            modo_telemetria()
        elif a.configurar_botao:
            modo_configurar_botao()
        elif a.descobrir_botao:
            modo_descobrir_botao()
        elif a.testar_macro:
            modo_testar_macro(a.testar_macro, cfg)
        else:
            modo_janela(cfg)
            return
    except KeyboardInterrupt:
        print("\nTchau.")
    except SystemExit as e:
        if e.code in (None, 0):
            return
        print(e.code)
        _avisar(str(e.code), modo_teste)
    except Exception as e:
        import traceback
        traceback.print_exc()
        _avisar(f"Deu erro: {type(e).__name__}: {e}", modo_teste)


def _avisar(texto, no_console):
    """Mostra o erro: no console dos modos de teste, ou numa caixa no modo janela."""
    if not EMPACOTADO:
        return
    if no_console:
        input("\nEnter para fechar.")
        return
    try:
        import tkinter as tk
        from tkinter import messagebox
        r = tk.Tk()
        r.withdraw()
        messagebox.showerror("AMS2 Engenheiro", texto, parent=r)
        r.destroy()
    except Exception:
        pass


if __name__ == "__main__":
    main()
