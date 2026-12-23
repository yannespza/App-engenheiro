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
- **Treino guiado (só em treino livre):** ao entrar no treino ele oferece um plano: 3 voltas de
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

## Acerto do carro (v0.17)

- **Ler o acerto:** com o carro na garagem, diga "lê meu acerto" (ou clique em **Ler acerto** na janela),
  abra a tela de ajustes do carro no jogo e passe por todas as abas, parando uns 3 segundos em cada. Ele diz
  quais abas faltam e guarda os valores por pista e carro em `acertos.json`.
- **Pedir ajuda:** conte o que sente: "sai de frente no meio de curva lenta", "a traseira escapa quando
  acelero", "ruim nas zebras", "sem reta". Ele junta o relato, os valores do seu acerto e a telemetria e
  sugere uma mudança com o valor atual e o novo. Quem muda é você; ele não mexe na tela de acerto.
- **Conferir se funcionou:** diga "mudei a barra da frente para 4" ou peça para ler de novo. Depois de 3
  voltas limpas ele compara tempo, travadas e patinadas com antes. Diga se melhorou ou piorou: o que piorou
  ele não sugere de novo naquele carro e pista.
- **Se ele leu errado:** diga "a asa traseira é 21". Sem leitura, você também pode falar os valores.
- **Como a leitura funciona:** o jogo criptografa os arquivos de acerto, então ele olha a tela. Só captura a
  janela do AMS2, só com o jogo em primeiro plano e só durante os 3 minutos depois do pedido. As imagens vão
  para o Gemini com a sua chave. Se a captura vier preta, use o jogo em janela sem bordas.
  `modelos_leitura_acerto` no `config.json` troca os modelos usados.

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
| `acerto_carro.py` | Leitura do acerto na tela, sugestões e histórico de mudanças |
| `teclas.py` | Macros de teclas do menu de box |
| `config.json` | Modelo, voz, push-to-talk, teclas e macros |
