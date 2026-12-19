# AMS2 Engenheiro

Engenheiro de corrida por voz para o Automobilista 2: lê a telemetria do jogo ao vivo,
conversa em português pelo Gemini Live e mexe no menu de box (combustível, pneus, pedido de box).

- **Instalar:** baixe o `AMS2-Engenheiro-Instalador.exe` da última versão em
  [Releases](../../releases/latest). Depois disso o app avisa sozinho quando tiver versão nova.
- Detalhes de uso e configuração: [LEIA-ME.md](LEIA-ME.md).

## Publicar uma versão nova

1. Mude `VERSAO` em `engenheiro.py` (ex.: `"0.5"`).
2. No GitHub, em Releases > "Draft a new release", crie a tag `v0.5` e clique em "Publish release".
   O GitHub Actions gera o instalador e anexa no release em uns 5 minutos.
