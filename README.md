# ableton-chat

Janela de chat **dentro do Ableton Live** (Max for Live + `jweb`, ou uma janela de app do navegador) que fala com o **Claude** ou com o **Hermes** e mexe no Live por ferramentas (tracks, clips, notas, devices, mixer, transporte).

Feito para **Windows** + Ableton Live 12 (Suite, para a janela dentro do Live).

## Como funciona (3 camadas)

```
┌────────────────────────── Ableton Live (Windows) ──────────────────────┐
│  device AbletonChat.amxd (jweb) ──► http://127.0.0.1:8790             │
│         │                                                             │
│  Remote Script "AbletonMCP" (127.0.0.1:9877) ◄──┐                     │
└─────────────────────────────────────────────────┼─────────────────────┘
                                                  │ socket JSON
   servidor local ableton-chat (:8790)            │
   ├─ UI (HTML/JS) + SSE                          │
   ├─ cérebro "claude"   → Claude Code CLI ──► MCP "ableton" (uvx mcp-server-ableton-live) ─┘
   ├─ cérebro "hermes"   → HTTP no api_server do Hermes (bloco ```ableton_calls```) ─► MCP idem
   └─ cérebro "anthropic"→ API Anthropic direta (loop de tool use) ─► MCP idem
```

| Camada | O que é | Onde |
|---|---|---|
| Ponte | Remote Script `AbletonMCP` do pacote [`mcp-server-ableton-live`](https://pypi.org/project/mcp-server-ableton-live/) 2.0.1 (73 ferramentas) | `Documentos\Ableton\User Library\Remote Scripts\AbletonMCP` |
| Cérebro | Claude Code CLI · Hermes · API Anthropic | servidor local no seu PC (`127.0.0.1:8790`) |
| Janela | device Max for Live com `jweb` (ou Edge/Chrome em modo app) | dentro/ao lado do Live |

> Só um Remote Script pode usar o nome `AbletonMCP` e a porta 9877. Se você tinha o `ableton-mcp` (ahujasid) instalado, o `install.ps1 -ReplaceRemoteScript` troca pelo deste projeto e guarda uma cópia do antigo.

## O que já funciona

- ✅ **Claude** com controle total do Live: Claude Code CLI + MCP, sessão contínua (`--resume`), ferramentas liberadas só as do Live (`mcp__ableton`).
- ✅ **Hermes** no chat: fala com o `api_server` do Hermes (OpenAI-compatível) e controla o Live por um protocolo de tools em texto (` ```ableton_calls [{"tool":…,"args":…}]``` `).
- ✅ **Anthropic API** direta (se você tiver chave): loop de tool use nativo, 73 tools.
- ✅ UI com histórico, toggle Claude/Hermes, indicador "Live on/off", chips de ferramenta, streaming.
- ✅ `install.ps1` + serviço no Agendador de Tarefas (sobe no logon) + `doctor` + testes.

## O que falta (fase 2)

- ⏳ **Hermes com tools nativas** (function calling de verdade): relay PC→NAS. Ver `docs/fase2-relay.md`. Hoje o modo Hermes controla o Live pelo protocolo de texto (~12 s por chamada).
- ⏳ Device `.amxd` pronto (o `.maxpat` precisa de 1 "Save As… Max for Live Device" no Max).

## Instalação

Pré-requisitos:

- **Ableton Live 12** (Suite para a janela dentro do Live; Standard/Intro usam a janela do navegador).
- **Git for Windows**: `winget install Git.Git` (para clonar e porque o Claude Code no Windows precisa dele).
- **Claude Code CLI** (só para o modo Claude): `irm https://claude.ai/install.ps1 | iex`, depois rode `claude` uma vez e faça login.

O `install.ps1` cuida do resto (uv, Python, Remote Script, config e serviço). No PowerShell:

```powershell
git clone https://github.com/anabastos/ableton-chat.git $HOME\ableton-chat
cd $HOME\ableton-chat
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

Depois, **uma vez só**, no Live:

1. Feche e abra o Live.
2. **Options › Settings › Link, Tempo & MIDI › Control Surface** → escolha `AbletonMCP` numa linha vazia; **Input/Output = None**. A barra de status mostra `AbletonMCP: Listening … on port 9877`.
3. Abra a janela:
   - **Dentro do Live (Max for Live):** abra `device\AbletonChat.maxpat` no Max → *File › Save As…* → **Max for Live MIDI Effect Device** (`.amxd`) → arraste para qualquer track.
     *Atalho:* crie um Max MIDI Effect novo, apague tudo e monte 3 objetos: `[loadbang]` → `[open http://127.0.0.1:8790/]` (message) → `[jweb]`.
   - **Fora do Live:** `.\scripts\open-browser.ps1` (janela de app do Edge/Chrome).
4. (Opcional) Chaves em `%USERPROFILE%\.ableton-chat\.env`: `ANTHROPIC_API_KEY=` para o modo Anthropic; `HERMES_API_KEY=` + `hermes.base_url` no `config.json` para o modo Hermes. O modo **Claude** não precisa de chave (usa o login do Claude Code).

## Como usar

- `qual o BPM e as tracks da sessão?`
- `cria uma track de kick com 4 no chão em C e um bass em F menor`
- `usa o write_clip_notation pra fazer um bassline syncopated de 2 compassos na track Bass`
- `descreve a cadeia de devices da track 2 e abaixa o Attack do serum pra 5 ms`

(Os modos `claude` e `anthropic` veem as 73 ferramentas do `mcp-server-ableton-live`; o modo `hermes` vê um subconjunto "core" de ~35 — mude `hermes.tools` para `"all"` ou uma lista no `config.json`.)

## Onde ficam as coisas

| Caminho | O que é |
|---|---|
| `%USERPROFILE%\.ableton-chat\config.json` | ajustes (porta, modelo, `hermes.base_url`, `hermes.tools`) |
| `%USERPROFILE%\.ableton-chat\.env` | `ANTHROPIC_API_KEY`, `HERMES_API_KEY` (só o seu usuário lê) |
| `%USERPROFILE%\.ableton-chat\mcp.json` | config MCP gerada pro Claude Code |
| `%USERPROFILE%\.ableton-chat\sessions.json` | histórico das conversas |
| `%USERPROFILE%\.ableton-chat\logs\` | `server.log`, `mcp.log` |
| Agendador de Tarefas › `ableton-chat` | serviço (`pythonw -m ableton_chat serve`, no logon) |
| `Documentos\Ableton\User Library\Remote Scripts\AbletonMCP\` | Remote Script |

## Diagnóstico

```powershell
.\scripts\doctor.ps1            # python, claude, uvx, Live na 9877, chaves
.\scripts\doctor.ps1 --mcp      # + testa o servidor MCP e o get_session_snapshot
Invoke-RestMethod http://127.0.0.1:8790/api/health
Stop-ScheduledTask ableton-chat; .\scripts\run.ps1     # servidor em primeiro plano
Start-ScheduledTask ableton-chat                       # volta o serviço
```

Problemas comuns:

- **`Live off` na UI / `Not connected to Ableton`**: o Control Surface não está em `AbletonMCP`, ou o Live não foi reiniciado depois do install.
- **`claude` não encontrado**: o serviço herda o PATH do logon. Depois de instalar o Claude Code, faça logoff/logon (ou `Stop-ScheduledTask ableton-chat; Start-ScheduledTask ableton-chat`), ou aponte `claude.bin` no `config.json` para o caminho completo do `claude.exe`.
- **`hermes` inacessível**: `hermes.base_url` precisa ser alcançável do PC (ex.: `http://<ip-do-NAS>:8642`); `127.0.0.1` só funciona se o Hermes roda no mesmo PC.
- **jweb em branco**: veja se `Invoke-RestMethod http://127.0.0.1:8790/api/health` responde; o `jweb` carrega no `loadbang`.
- **Script bloqueado ("execution of scripts is disabled")**: rode com `powershell -ExecutionPolicy Bypass -File .\install.ps1`.

Desinstalar o serviço: `.\scripts\uninstall.ps1`.

## Desenvolvimento

```powershell
cd server; python -m ableton_chat serve --port 8790
python -m unittest discover -s tests       # 17 testes, sem Live nem internet
```

Testes usam um MCP fake (`tests/fake_mcp_server.py`), um `claude` fake que emite `stream-json` (`tests/fake_claude.py`) e servidores HTTP fake para Hermes/Anthropic.

## Licença

MIT
