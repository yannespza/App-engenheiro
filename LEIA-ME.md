# Engenheiro de corrida por voz (AMS2 + Gemini Live)

Programa em Python que lê a telemetria do Automobilista 2 ao vivo e conversa com você por voz,
em português, usando o Gemini Live. Ele responde perguntas sobre a corrida (posição, gaps,
piloto à frente, tempos, combustível, pneus) e mexe no menu de box por teclas.

## Antes de tudo (uma vez)

1. **Python 3.11 ou mais novo** instalado (python.org, marque "Add to PATH").
2. **AMS2:** Opções > Sistema > Shared Memory = "Project CARS 2".
3. **AMS2, controles:** Ciclo ICM = `E`, ICM cima/baixo/esquerda/direita = `W`/`S`/`A`/`D`,
   Pedido de box (Pit Request) = `Q` (pode ser a tecla secundária).
   Dá pra trocar em `config.json` > `teclas_do_jogo`.
4. **Chave do Gemini:** crie em https://aistudio.google.com ("Get API key"), gratuita.
   Cole só a chave num arquivo `chave.txt` nesta pasta.

## Rodar

- `iniciar.bat` liga o engenheiro (na primeira vez instala tudo sozinho).
- `iniciar.bat --telemetria` só mostra os dados do jogo, sem IA. Bom pra testar primeiro.
- `iniciar.bat --configurar-botao` escolhe o botão do volante para falar.
- `iniciar.bat --testar-macro pedir_box` aperta as teclas da macro 5 s depois (vá pro jogo).

## Janela do programa

Ao abrir, aparece a janela do engenheiro. Ela mostra se está conectado, a pista, o carro, a sua
posição e a conversa. Uns segundos depois de conectar, ela minimiza sozinha para a barra de
tarefas. A bolinha fica verde quando está conectado e azul enquanto você segura o botão de falar.
Para fechar o engenheiro, use "Sair" ou o X da janela. Os atalhos de teste (telemetria, botão do
volante, chave) abrem uma janela de texto separada.

## Falar com o engenheiro

Por padrão é push-to-talk: segure `F9` enquanto fala. Para usar um botão do volante,
abra o atalho "AMS2 Engenheiro - botão de falar" (ou `iniciar.bat --configurar-botao`)
e aperte o botão que quiser. Ele fica salvo; F9 continua valendo.
Com `"ativo": false` o microfone fica sempre aberto (só recomendado com headset).

Exemplos: "qual o gap pro carro da frente?", "quem tá na minha frente?", "quanto combustível
eu tenho pra terminar?", "como estão os pneus?", "pede box nessa volta", "coloca 30 litros",
"troca pra pneu de chuva na parada", "box daqui 3 voltas sem trocar pneu".

Ele também avisa sozinho quando o combustível fica para menos de 3 voltas e quando o pneu passa de 60%.

## Rádio e estratégia (v0.8)

- **Silêncio inteligente:** o engenheiro só começa a falar na reta (sem curva nem freada), parado
  ou no box. Resposta a uma pergunta sua espera no máximo 1,5 s; aviso espontâneo espera até 8 s.
  Desliga com `"silencio_inteligente": false` no config.json.
- **Rádio espontâneo:** avisa sozinho quando um rival perto entra ou sai do box, quando o de trás
  está tirando tempo ou você está alcançando o da frente, chuva começando ou parando, ganho e perda
  de posição, volta mais rápida, faltam 5 voltas, última volta e janela de box.
  Desliga com `"radio_espontaneo": false`.
- **Estratégia ao vivo:** pergunte "e se eu parar agora?", "dá undercut?" ou "quando eu paro?".
  Ele calcula a perda no box (medida nas paradas que acontecem na corrida, ou 25 s até medir; dá pra
  fixar com `"perda_box_s": 22`), a posição em que você volta, atrás de quem, e a melhor volta para
  parar dentro da janela de combustível.

## Spotter e comandos rápidos (v0.10)

- **Spotter:** avisa "carro à esquerda", "carro à direita", "três lado a lado" e "livre", além de
  bandeira amarela, amarela dupla, azul e a volta da verde. Usa frases gravadas com a voz pt-BR do
  Windows (criadas na primeira vez em `%APPDATA%\AMS2 Engenheiro\frases`), então sai na hora.
  Desliga com `"spotter": false`.
- **Comandos rápidos:** segure o botão e diga
  - "box, box": pede o box na hora;
  - "repete": repete a última fala do engenheiro;
  - "fica quieto": desliga o rádio espontâneo (ele ainda responde quando você pergunta);
  - "pode falar": liga de novo.
  Desliga com `"comandos_rapidos": false`.

## Coach, classificação e treino guiado (v0.11)

- **Coach:** a cada volta limpa ele compara com a sua melhor e, em treino e classificação, avisa
  onde perdeu mais tempo (trecho da pista) e por quê: freou antes, passou mais lento no ponto mais
  lento ou acelerou mais tarde. Pergunte "onde eu tô perdendo tempo?" a qualquer hora.
- **Classificação:** na volta de saída avisa a temperatura dos pneus e se tem tráfego antes de abrir a
  volta; depois de cada volta, a posição e quanto falta para a pole.
- **Treino guiado (só em treino livre):** peça "treino guiado" e ele conduz 3 voltas de
  referência, 5 voltas medindo consumo e uma simulação de corrida de 8 voltas. Diga "bora" para começar.

## Carro, acerto, economia e metas (v0.12)

- **Alertas do carro:** água ou óleo superaquecendo, freio passando de ~950 graus, dano novo (asa,
  motor, suspensão, freio) com a dica de parar ou não, e o pior pneu em 75% e 85% de desgaste.
- **Acerto:** diga "tá saindo de frente no meio da curva" (ou de traseira, travando freio, sem reta,
  quicando). Ele olha as temperaturas de pneu dentro/meio/fora, pressões e freios da última volta e
  sugere uma ou duas mudanças pequenas. Você aplica no box.
- **Modo economia:** "preciso economizar". Ele calcula a meta de litros por volta para chegar ao fim e
  avisa a cada volta se você passou da meta e como economizar.
- **Metas:** "três voltas abaixo de 1:32", "chegar a 1 segundo do da frente em 5 voltas", "subir para
  P3 em 10 voltas", "5 voltas gastando no máximo 2 litros". Ele acompanha e diz se cumpriu.

## Personalidade, briefing e memória (v0.13)

- **Personalidade:** calmo (padrão), bravo ou engraçado. Diga "seja engraçado" ou "fica mais calmo";
  fica salvo. Ele reage no estilo a ultrapassagens, posições perdidas, rodadas, batidas e ao resultado.
- **Briefing:** parado no grid antes da largada, ele faz um briefing curto: voltas, se o combustível dá
  (pelo seu consumo de antes nessa pista), clima e quem vigiar.
- **Memória do piloto:** guarda por pista e carro o seu recorde, consumo médio, voltas invalidadas,
  rodadas e resultados (em `%APPDATA%\AMS2 Engenheiro\memoria.json`). Ele avisa quando você bate o
  recorde. Pergunte "qual meu recorde aqui?".

## Relatório, entrevista e painel no celular (v0.14)

- **Relatório pós-corrida:** quando a corrida termina, ele salva um relatório (largada, chegada,
  melhor volta, média, regularidade, paradas e o tempo de cada volta) em
  `%APPDATA%\AMS2 Engenheiro\relatorios`, para abrir no navegador.
- **Entrevista:** depois do resultado ele pergunta se você quer a entrevista de fim de corrida e vira
  um repórter de TV, uma pergunta por vez.
- **Painel no celular:** com o engenheiro conectado, o rádio da janela mostra um endereço como
  `http://192.168.0.10:8787`. Abra no navegador do celular, no mesmo Wi-Fi: é o mesmo painel da janela
  (posição, volta, combustível, gaps, pneus, bandeira e rádio). Na primeira vez o Windows pode
  perguntar se libera o programa na rede: escolha só "Redes privadas". Desliga com
  `"painel_celular": false`.

## Setores, punições e pilotagem (v0.16)

- **Setores:** compara os seus setores com os do carro da frente e de trás (média das últimas voltas
  limpas) e avisa onde atacar ou defender. Na janela e no celular, verde é onde você ganha e vermelho
  onde perde. Pergunte "onde eu ataco ele?" ou "qual minha volta ideal?".
- **Punições e bandeiras:** avisa drive-through e stop-and-go, seus e dos rivais próximos, o motivo da
  amarela, quem está parado à frente e a amarela geral.
- **Pilotagem:** roda travando ou patinando sempre no mesmo lugar, saída de pista, correções de
  traseira, toques (com quem e se deu dano), limitador, ponto de troca de marcha, embreagem e análise
  da largada. Pergunte "como tá minha pilotagem?" ou "como foi minha largada?".
- **Acerto com dados:** as sugestões agora usam ABS, controle de tração, asas, forças G, altura mínima
  e curso da suspensão medidos na pista.
- **Vento:** avisa quando ele muda. O jogo não diz se é contra ou a favor.
- **Registro:** `campos.json` guarda quais dados o jogo preenche em cada carro, e o registro da vez
  anterior fica em `engenheiro-anterior.log`.

## Sessões e acerto do carro (v0.19)

- **Ele sabe em que sessão você está.** No treino, fala de acerto, consumo e ritmo, sem posição nem perda no box. Na
  classificação, fala de volta rápida e da hora de sair. Na corrida, fala de stints, combustível e rivais.
- **Plano da sessão:** ao trocar de sessão ele propõe o que fazer. Pergunte "qual o plano?" para ouvir as saídas, com
  voltas e litros, dentro do tempo que resta.
- **Ele muda o acerto por você.** Na garagem, com a tela de setup aberta, conte o que sente ("sai muito de frente na
  entrada e escapa de traseira na saída") e solte o mouse. Ele passa pelas abas, muda de 3 a 6 ajustes que se completam
  e confere cada valor na tela. Depois diz o que mudou.
- **Valores ditados:** "põe asa traseira 22", "sobe dois cliques a barra da frente".
- **Câmbio:** "não chego na sétima" encurta a marcha final; "segunda mais longa" muda só essa marcha, sem passar das
  vizinhas.
- **Desfazer:** "desfaz" volta o último pacote inteiro.
- **Para retomar o mouse, é só mexer nele.** Ele também para se você sair do jogo ou for para a pista. Ele nunca clica em
  Redefinir, Feito ou Voltar: quando ele terminar, aperte Feito você mesmo.
- **Depois de mudar,** faça 3 voltas limpas. Ele compara com antes e pergunta se melhorou. O que piorou não volta a ser
  sugerido do mesmo jeito.
- **A leitura da tela é feita no seu PC**, sem mandar imagem para o Gemini. Se o leitor local não funcionar, ele volta à
  leitura pelo Gemini e não mexe na tela.
- Para ele nunca mexer no setup, ponha `"mexer_no_setup": false` no `config.json`.
- O que ele sabe de acerto, com as fontes, está em `conhecimento.py`. As doses são um ponto de partida, por isso vale a
  comparação das voltas.

## Menu de box (como as macros funcionam)

As macros foram calibradas no seu AMS2. Elas apertam `E` (abre o menu na última página usada),
descem até Combustível ou Pneus na página **PIT STOP**, ajustam e fecham pelo FECHAR.

- **Deixe o menu fechado na página PIT STOP.** Se você fechar o menu em outra página (Ajuste,
  Diferencial, HUD), a próxima macro vai mexer na página errada.
- Combustível: 1 toque = 1 litro. Quando você está parado no grid antes da largada (ou no box
  em treino e classificação), ele zera o combustível do menu sozinho, com o AMS2 em primeiro
  plano. Assim, na pista, cada ajuste é só a diferença: uns 2 a 5 s de menu aberto.
- Pneus: Nenhum, Slick duro, Slick macio, Intermediário, Chuva, Auto. por Clima. O programa
  supõe que começa em "Nenhum". Se você mudar pneu ou estratégia na mão, ele perde a conta;
  reinicie o engenheiro.

## Ainda a conferir

- **Pressão dos pneus**: o jogo diz que manda em PSI; conferir no primeiro teste.
- **Modelo**: `gemini-3.1-flash-live-preview` (tem plano gratuito). Se o Google trocar o nome,
  é só mudar `modelo` no `config.json`.

## Arquivos

| Arquivo | O que faz |
| --- | --- |
| `engenheiro.py` | Voz, conversa com o Gemini e ferramentas |
| `telemetria.py` | Classificação, gaps, combustível, pneus e avisos |
| `ams2_shm.py` | Leitura da memória compartilhada do jogo |
| `acerto_carro.py` | Pacote de mudanças de acerto, histórico e comparação das voltas |
| `tela_acerto.py` | Lê e muda os valores na tela de setup do jogo |
| `conhecimento.py` | Efeito de cada ajuste e cálculo do pacote |
| `sessoes.py` | Treino, classificação ou corrida: foco, plano e avisos de cada uma |
| `teclas.py` | Macros de teclas do menu de box |
| `config.json` | Modelo, voz, push-to-talk, teclas e macros |
