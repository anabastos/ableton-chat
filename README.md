# ableton-chat

Janela de chat **dentro do Ableton Live** (Max for Live + `jweb`, ou janela de navegador) que fala com o **Claude** ou com o **Hermes** e mexe no Live por ferramentas (tracks, clips, notas, devices, mixer, transporte).

## Como funciona (3 camadas)

```
┌────────────────────────── Ableton Live (Mac) ──────────────────────────┐
│  device AbletonChat.maxpat (jweb) ──► http://127.0.0.1:8790           │
│         │                                                             │
│  Remote Script "AbletonMCP" (porta 9877) ◄──┐                         │
└─────────────────────────────────────────────┼─────────────────────────┘
                                              │ socket JSON
   servidor local ableton-chat (:8790)        │
   ├─ UI (HTML/JS) + SSE                      │
   ├─ cérebro "claude"  → Claude Code CLI ──► MCP "ableton" (uvx mcp-server-ableton-live) ─┘
   ├─ cérebro "hermes"  → HTTP no api_server do Hermes (bloco ```ableton_calls```) ─► MCP idem
   └─ cérebro "anthropic" → API Anthropic direta (loop de tool use) ─► MCP idem
```

| Camada | O que é | Onde |
|---|---|---|
| Ponte | Remote Script `AbletonMCP` (do pacote `mcp-server-ableton-live`, 73 ferramentas) | User Library/Remote Scripts (o `install.sh` copia) |
| Cérebro | CLI do Claude Code · Hermes · API Anthropic | servidor local no seu Mac |
| Janela | device Max for Live com `jweb` (ou Chrome em modo app) | dentro/ao lado do Live |

## O que já funciona

- ✅ **Claude** com controle total do Live: Claude Code CLI + MCP, sessão contínua (`--resume`), ferramentas liberadas só as do Live (`mcp__ableton`).
- ✅ **Hermes** no chat: fala com o `api_server` do Hermes (OpenAI-compatível) e **controla o Live** por um protocolo de tools em texto (` ```ableton_calls [{"tool":…,"args":…}]``` `). Testado contra o Hermes real: ele responde o bloco.
- ✅ **Anthropic API** direta (se você tiver chave): loop de tool use nativo, 73 tools.
- ✅ UI com histórico, toggle Claude/Hermes, indicador "Live on/off", chips de ferramenta, streaming.
- ✅ `install.sh` (macOS) + LaunchAgent (sobe no login) + `doctor` + testes.

## O que falta (fase 2)

- ⏳ **Hermes com tools nativas** (function calling de verdade, sem protocolo de texto): precisa de um relay reverso Mac→NAS + MCP na porta 9877 do container. Ver `docs/fase2-relay.md`. Hoje o modo Hermes já controla o Live, mas com o protocolo de texto (mais lento, ~12 s por chamada).
- ⏳ Device `.amxd` pronto (o `.maxpat` precisa de 1 "Save As Max for Live Device" no Max).
- ⏳ Windows/Linux.

## Instalação (macOS, ~5 min)

```bash
git clone https://github.com/anabastos/ableton-chat.git ~/ableton-chat
cd ~/ableton-chat && ./install.sh
```

O `install.sh` faz: instala `uv`, copia o Remote Script para a User Library, cria `~/.ableton-chat/config.json` + `.env`, registra o LaunchAgent e sobe o servidor em `http://127.0.0.1:8790`.

Depois, **uma vez só**, no Ableton Live 12:

1. Reinicie o Live.
2. **Settings › Link, Tempo & MIDI › MIDI › Control Surface** → escolha `AbletonMCP` numa linha vazia; **Input/Output = None**. A barra de status mostra `AbletonMCP: Listening … on port 9877`.
3. Abra a janela:
   - **Dentro do Live (precisa de Max for Live — Live 12 Suite):** abra `device/AbletonChat.maxpat` no Max → *File › Save As…* → salve como **Max for Live MIDI Effect Device** (`.amxd`) → arraste para qualquer track.
     *Deu preguiça?* Crie um Max MIDI Effect novo, apague tudo e monte 3 objetos: `[loadbang]` → `[open http://127.0.0.1:8790/]` (message) → `[jweb]`.
   - **Sem Max for Live (Standard/Intro):** `./scripts/open-browser.sh` (janela de app do Chrome). Funciona igual.
4. (Opcional) Chaves em `~/.ableton-chat/.env`: `ANTHROPIC_API_KEY=` para o modo Anthropic. O modo **Claude** não precisa (usa o login do Claude Code CLI). O modo **Hermes** precisa de `HERMES_API_KEY=` e de `hermes.base_url` apontando para o seu Hermes.

## Como usar

- `qual o BPM e as tracks da sessão?`
- `cria uma track de kick com 4 no chão em C e um bass em F menor`
- `usa o write_clip_notation pra fazer um bassline syncopated de 2 compassos na track Bass`
- `descreve a cadeia de devices da track 2 e abaixa o Attack do serrum pra 5 ms`
- `exporta o snapshot da sessão`

(Os nomes das ferramentas são os do `mcp-server-ableton-live`: `create_track`, `create_clip`, `write_clip_notation`, `edit_notes`, `insert_device`, `get_session_snapshot`, `generate_drums`, `apply_recipe`, … O modo `claude` e o `anthropic` veem os 73; o modo `hermes` vê um subconjunto "core" de ~35 — mude `hermes.tools` para `"all"` ou uma lista no `config.json`.)

## Onde ficam as coisas

| Caminho | O que é |
|---|---|
| `~/.ableton-chat/config.json` | ajustes (porta, modelo, `hermes.base_url`, `hermes.tools`) |
| `~/.ableton-chat/.env` | `ANTHROPIC_API_KEY`, `HERMES_API_KEY` (chmod 600) |
| `~/.ableton-chat/mcp.json` | config MCP gerada pro Claude Code |
| `~/.ableton-chat/sessions.json` | histórico das conversas |
| `~/.ableton-chat/logs/` | `server.log`, `mcp.log`, `launchd.*.log` |
| `~/Library/LaunchAgents/co.portellolabs.abletonchat.plist` | serviço |
| `~/Music/Ableton/User Library/Remote Scripts/AbletonMCP/` | Remote Script |

## Diagnóstico

```bash
./scripts/doctor.sh          # python, claude, uvx, Live na 9877, chaves
./scripts/doctor.sh --mcp    # + testa o servidor MCP e o get_session_snapshot
curl -s http://127.0.0.1:8790/api/health
./scripts/run.sh             # roda em primeiro plano (log no terminal)
cd server && python3 -m ableton_chat ask --brain claude "qual o BPM?"
```

Problemas comuns:

- **`Live off` na UI / `Not connected to Ableton`**: o Control Surface não está em `AbletonMCP`, ou o Live não foi reiniciado depois do install.
- **`claude` não encontrado** (LaunchAgent não acha o PATH): instale o CLI (`npm i -g @anthropic-ai/claude-code`) ou aponte `claude.bin` no `config.json` para o caminho absoluto.
- **`hermes` inacessível**: `hermes.base_url` precisa estar alcançável do seu Mac; local `http://127.0.0.1:8642` só funciona se o Hermes roda na mesma máquina.
- **jweb em branco**: veja se `curl http://127.0.0.1:8790/api/health` responde; o `jweb` carrega no `loadbang`.

## Desenvolvimento

```bash
cd server && python3 -m ableton_chat serve --port 8790
python3 -m unittest discover -s tests            # 17 testes, sem Live nem internet
```

Testes usam um MCP fake (`tests/fake_mcp_server.py`), um `claude` fake que emite `stream-json` (`tests/fake_claude.py`) e servidores HTTP fake para Hermes/Anthropic.

## Licença

MIT
