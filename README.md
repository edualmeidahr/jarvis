# Jarvis

Assistente de voz para o meu Linux (GNOME com Wayland). Roda quase tudo localmente: a palavra de ativação, a transcrição e a voz. A parte que precisa pensar vai para o Claude Code.

## O que ele faz

- **"Ei Jarvis"** acorda o assistente, e `Insert` dita texto para o clipboard. Depois de uma resposta falada, ele ouve mais 5 segundos sem precisar do nome. Se você começar a falar enquanto ele fala, ele se cala e escuta.
- **Cérebro sempre ligado**: o serviço `jarvis-cerebro` mantém uma sessão do Claude aberta. Cada pergunta sai em ~1,5 s em vez de ~4 s, porque não paga a partida do `claude` toda vez, e a sessão acompanha a conversa. Sem ele, o Jarvis chama o `claude` direto, como antes.
- **Microfone sem eco**: o serviço `jarvis-aec` cria um microfone virtual que subtrai o que sai pelas caixas (cancelamento de eco do WebRTC, dentro do PipeWire). A escuta e o ditado usam esse microfone; o Meet e o resto continuam no normal. Sem o serviço, tudo funciona com o microfone normal.
- **Música e mídia**: toca no Spotify (sem janela, no dispositivo "Jarvis"), no YouTube Music ou no YouTube, pausa, pula e controla o volume. A música abaixa sozinha enquanto ele fala.
- **Modo descoberta**: "Ei Jarvis, modo descoberta" pergunta um gênero ou uma música de partida ("toca músicas novas parecidas com Evidências" já vai direto). A base começa a tocar em ~2 s; enquanto isso o Claude sugere músicas da mesma cena, a busca do Spotify acha cada uma, e sai tudo o que você já ouviu (tocadas, mais ouvidas, curtidas e descobertas anteriores). A fila de ~25 músicas de muitos artistas entra no lugar da base sem cortar a música (`bin/descoberta.py`).
- **Apps e sites**: abre por nome ("abre o Obsidian").
- **Bom dia**: "bom dia" (ou o primeiro "Ei Jarvis" sozinho da manhã) traz clima, reuniões, GitLab, tarefas, três notícias e quantas melhorias ele ganhou desde ontem (os commits deste repositório), e termina oferecendo algo. "Vai chover amanhã?" e "quais as notícias?" respondem na hora.
- **Personalidade**: o tom do J.A.R.V.I.S. do filme, calmo e com humor seco; o tratamento ("senhor") é configurável.
- **Trabalho**: painel do GitLab às 7h (ou assim que a máquina ligar e a VPN entrar, pelo `manha-vigia.sh`), agenda do Google e lembrete de reunião 15 minutos antes. Também cria e edita tarefas no quadro do Obsidian.
- **Lembretes e rotinas**: "me lembra daqui a 20 minutos de…", "toda sexta às 17h me lembra de…".
- **Memória**: "lembra que…" guarda o fato numa nota do vault. Ele também lembra os últimos 5 minutos de conversa.
- **Claude**: perguntas livres, busca na web, resumo da página aberta, "o que tem na minha tela?" e "traduz isso" (o texto selecionado).
- **A tela**: "abre a tela" abre uma janela em tela cheia com a esfera no centro (a cor diz se ele está parado, ouvindo, pensando ou falando), relógio, cartões de clima, agenda, lembretes, trabalho, música e notícias, e a legenda da frase que ele está falando. O cartão do assunto acende enquanto ele fala dele. Servida pelo `jarvis-tela` em `http://127.0.0.1:8765`, só para esta máquina. Cinco abas (atalhos `1` a `5`; `Esc` volta ao Início):
  - **Início**: a tela de sempre. Parada no canto, o ponteiro some.
  - **Conversa**: as trocas de hoje e uma caixa para pedir em texto (`/` foca nela), que vai ao Jarvis como se fosse falado. Do lado, volume, mudo e os botões do `config/deck.json`.
  - **Música**: o que toca (capa, progresso, anterior/play/próxima), a fila do Spotify e as suas playlists (um clique toca). Tocar por texto vai direto ao `acao.py`, sem o Jarvis falar; o modo descoberta por texto passa por ele, como pela voz.
  - **Trabalho**: seus MRs, os para revisar e as suas threads nos MRs dos outros, com a thread na sua vez em laranja (um clique abre a thread no GitLab); a agenda de hoje com "Entrar" no Meet; as tarefas abertas do quadro, com concluir (pede confirmação) e criar para hoje ou amanhã. Os links saem do `gitlab.json` e do `agenda.json` pelo número ou id: a página nunca manda uma URL.
  - **Jarvis**: o rastro dos últimos pedidos (o que ele ouviu, como entendeu, o que respondeu e se ouviu a continuação, com o motivo quando não ouviu), os serviços com botão de reiniciar, a memória e os lembretes (apagar pede confirmação). O rastro vem do `bin/rastro.py`; `rastro.py` no terminal mostra o mesmo.

  Fora do Início, 90 s sem mexer voltam para o Início, e o bom dia sempre volta. Se o serviço reinicia, a página se recarrega sozinha. As ações passam pelo `bin/comandos.py`, uma lista fechada, e cada pedido precisa do token da página, do `Host` 127.0.0.1 e da própria origem: sem isso, qualquer site aberto no Chrome conseguiria disparar uma ação aqui.
- **O deck**: uma página de botões para o celular, tipo Stream Deck. Mostra o que está tocando, a próxima reunião e uma barra de volume com mudo. Tem botões de música, modos, mudo do microfone, GitLab, Obsidian e liga/desliga do "Ei Jarvis". "Pedir ao Jarvis" abre uma conversa: o texto (digitado ou ditado pelo teclado do celular) vai para ele como se fosse falado, e a resposta aparece no celular. `/#conversa` abre direto nela. Cabe inteira na tela, em pé ou deitado. Os botões ficam em `config/deck.json`, e a página se refaz sozinha quando o arquivo muda. Servido pelo `jarvis-deck` na porta 8766. É o único serviço que escuta na rede: pede uma chave (o celular lê um QR uma vez, com `deck.py qr`) e só atende a rede local, nunca a VPN.
- **Modos** (`bin/modo.py`, também pelo deck): **reunião** liga o "não perturbe", liga o microfone, pausa a música e abre o Meet da reunião; desligar devolve tudo, inclusive a música. **Foco** liga o "não perturbe" por 25 minutos e avisa no fim. Com "não perturbe" o Jarvis não fala e o lembrete de reunião não aparece, então o foco acaba 2 minutos antes da próxima reunião.
- **Ponto na barra do GNOME**: mostra se ele está parado, ouvindo, pensando ou falando.

## Peças

| Pasta | O quê | Instalado em |
|---|---|---|
| `bin/` | todos os scripts | `~/.claude/bin` (link) |
| `gnome/` | extensão do ponto na barra | `~/.local/share/gnome-shell/extensions/` (link) |
| `tela/` | a página da tela (esfera, cartões, legenda) e a do deck | servidas pelo `bin/tela.py` e pelo `bin/deck.py` |
| `chrome/` | extensão "Jarvis Música" (YouTube Music e leitura de página) | `~/.local/share/jarvis/extensao` (link) |
| `systemd/` | escuta do "Ei Jarvis", microfone sem eco e timers do trabalho | `~/.config/systemd/user/` (link) |
| `config/` | artistas (vocabulário do Whisper), pronúncia, o microfone sem eco (`pipewire/`) e o player do Spotify (`spotifyd/`) | `~/.config/jarvis/` (link) |

Os caminhos de sempre são links para este repositório. Editar em qualquer um dos dois lados é a mesma coisa.

### Ferramentas (servidor MCP)

`bin/mcp_jarvis.py` expõe as ações do Jarvis como ferramentas MCP: tarefas do quadro, pendências do GitLab, agenda, lembretes, memória, música, volume, futebol e notícias. Cada ferramenta só chama o script de sempre (`tarefa.sh`, `editar-tarefa.py`, `acao.py`...). O mesmo servidor atende três clientes:

- o cérebro do Jarvis (`jarvis.comando_claude`), com `--strict-mcp-config` para nenhum outro servidor subir;
- o Claude Code (`claude mcp add --scope user jarvis`);
- o Claude Desktop (`mcpServers.jarvis` em `~/.config/Claude/claude_desktop_config.json`).

`./install.sh mcp` registra nos dois últimos. `JARVIS_MCP=0` no `local.env` volta o cérebro aos scripts por Bash. Ferramenta nova: entra na lista `FERRAMENTAS` do `mcp_jarvis.py` e, se o Jarvis precisar saber quando usar, numa linha das `INSTRUCOES` do `jarvis.py`.

## Fora do repositório

- `~/.config/jarvis/local.env`: endereço do GitLab, usuário e projeto, ou seja, o que é da empresa. O modelo está em `config/local.env.exemplo`.
- Tokens e credenciais ficam no chaveiro do sistema (`secret-tool`), nunca em arquivo.
- Modelos baixados (Whisper, voz, palavra de ativação) e o ambiente Python ficam em `~/.local/share`. O `install.sh` baixa tudo de novo.

## Montar em outra máquina

```bash
git clone https://github.com/<usuario>/jarvis ~/projetos/jarvis
cd ~/projetos/jarvis
./install.sh            # links, Python, voz, Whisper, atalhos e o serviço do "Ei Jarvis"
./install.sh trabalho   # só na máquina do trabalho: timers do GitLab e da agenda
./install.sh spotify    # opcional, com Premium: o player do Spotify (spotifyd) e o login dele
./install.sh deck       # opcional: a página de botões para o celular (porta 8766 na rede de casa)
./install.sh mcp        # registra as ferramentas no Claude Code e no Claude Desktop (o "tudo" já faz)
```

### Spotify

São duas peças, cada uma com o seu login:

1. **O player** (`spotifyd`, serviço `jarvis-spotifyd`): toca o som, sem janela. Aparece na sua conta como o dispositivo "Jarvis". A descoberta na rede fica desligada, então ninguém mais na rede vê esse dispositivo. O login fica em `~/.cache/spotifyd`.
2. **O controle** (`bin/spotify.py`): a Web API do Spotify manda o player tocar. Precisa de um app seu em developer.spotify.com, com redirect `http://127.0.0.1:8899/callback`. O Client ID vai no `local.env` (`JARVIS_SPOTIFY_CLIENT_ID`, junto com `JARVIS_MUSICA=spotify`). Depois rode `~/.claude/bin/spotify.py configurar` uma vez. O login é PKCE (sem Client secret) e o refresh token fica no chaveiro.

Com o Spotify fora do ar (sem rede, sem login), o pedido de música cai no YouTube Music. A trilha do bom dia continua vindo de arquivo (`bin/trilha.py`).

No fim, o `install.sh` lista o que precisa ser feito à mão: carregar a extensão no Chrome, sair e entrar na sessão e instalar os pacotes do sistema que faltarem. Precisa de:

- `pipewire` (`pw-record`, `pw-play`, `wpctl`);
- `wl-clipboard`;
- `libsecret-tools` (`secret-tool`);
- `libnotify-bin`;
- o Claude Code instalado e logado;
- `cmake` e `g++` para compilar o whisper.cpp.

## Voz treinada (opcional)

`voz-treino/` gera uma voz Piper própria: `frases.txt` (frases genéricas), `gerar.py` (fala cada frase uma vez por uma voz do Fish Audio; a chave fica no chaveiro), `empacotar.py` (confere cada áudio com o Parakeet e monta o zip) e `treinar-no-colab.ipynb` (ajusta a voz Faber numa GPU do Colab). O áudio e o modelo ficam fora do repositório, em `~/.local/share/jarvis/voz-treino/`: a voz imita um dublador real, é só para uso pessoal.

## Atalhos

| Tecla | Faz |
|---|---|
| `Insert` | grava e para (ditado ou pedido) |
| `Ctrl+Alt+X` | cancela a gravação |
| `Ctrl+Alt+J` | liga e desliga o "Ei Jarvis" |
| `Ctrl+Alt+M` | atualiza o painel do GitLab (também: `manha` no terminal) |
| `Ctrl+Alt+N` | captura rápida de um pedido para o quadro |

## Teste das frases

`tests/rodar.py` confere se cada frase real (tirada do `voz.log`) vira o comando certo. Rode antes de mexer no reconhecimento, e acrescente em `tests/frases.tsv` cada frase nova que der errado. `tests/rodar.py --ver "frase"` mostra o que uma frase vira hoje.

## Onde olhar quando algo dá errado

- `$XDG_RUNTIME_DIR/voz/voz.log`: o que o Whisper ouviu.
- `$XDG_RUNTIME_DIR/voz/escuta.log`: quando acordou, com qual nota e por que não ouviu.
- `gnome-extensions info jarvis@eduardo.almeida`: erro da extensão da barra.
- `$XDG_RUNTIME_DIR/voz/volume.log`: cada mudança de volume, com o valor do Jarvis e o que o GNOME mostra.
- Som do Jarvis ou do Chrome baixo demais: `wpctl status`, depois `wpctl set-volume <id> 1.0`.
