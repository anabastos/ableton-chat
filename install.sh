#!/usr/bin/env bash
# Instalador do ableton-chat para macOS: dependencias, Remote Script do Live,
# config inicial, servico (LaunchAgent) e checagem de saude.
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_HOME="${ABLETON_CHAT_HOME:-$HOME/.ableton-chat}"
PYTHON_BIN="${PYTHON_BIN:-$(command -v python3 || true)}"
LABEL="co.portellolabs.abletonchat"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PORT="${ABLETON_CHAT_PORT:-8790}"
MCP_PKG="mcp-server-ableton-live@2.0.1"

say()  { printf '\033[1;33m▸\033[0m %s\n' "$*"; }
ok()   { printf '\033[1;32m✓\033[0m %s\n' "$*"; }
warn() { printf '\033[1;35m!\033[0m %s\n' "$*"; }

if [ "$(uname -s)" != "Darwin" ]; then
  warn "isto foi feito para macOS; o resto do script deve funcionar mas o LaunchAgent nao."
fi
if [ -z "$PYTHON_BIN" ]; then
  echo "python3 nao encontrado. Rode: xcode-select --install" >&2
  exit 1
fi
ok "python3: $PYTHON_BIN ($($PYTHON_BIN --version 2>&1))"
mkdir -p "$APP_HOME/logs"

# 1) uv/uvx ------------------------------------------------------------------
say "Verificando uv/uvx (baixa e roda o MCP server do Ableton)"
if ! command -v uvx >/dev/null 2>&1; then
  if command -v brew >/dev/null 2>&1; then
    brew install uv
  else
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
  fi
fi
ok "uvx: $(command -v uvx)"

# 2) Remote Script do Live ---------------------------------------------------
say "Instalando o Remote Script AbletonMCP na User Library do Live"
if uvx "$MCP_PKG" install; then
  ok "Remote Script instalado (pasta Remote Scripts/AbletonMCP)"
else
  warn "o instalador do Remote Script falhou. Tente: uvx $MCP_PKG install --target \"\$HOME/Music/Ableton/User Library/Remote Scripts\""
fi

# 3) Claude Code CLI ---------------------------------------------------------
if command -v claude >/dev/null 2>&1; then
  ok "Claude Code CLI: $(claude --version 2>/dev/null | head -1)"
else
  warn "CLI 'claude' nao encontrado — o modo Claude precisa dele. O modo Hermes funciona sem."
fi

# 4) config inicial ----------------------------------------------------------
say "Criando config em $APP_HOME"
if [ ! -f "$APP_HOME/config.json" ]; then
  (cd "$REPO_DIR/server" && "$PYTHON_BIN" -c "from ableton_chat.config import load_config; load_config()")
fi
if [ ! -f "$APP_HOME/.env" ]; then
  cat > "$APP_HOME/.env" <<'EOF'
# ableton-chat — segredos (chmod 600). Descomente e preencha o que for usar.
#ANTHROPIC_API_KEY=sk-ant-...        # modo "anthropic" (API direta)
#HERMES_API_KEY=...                  # modo "hermes" (api_server do Hermes na sua base_url)
EOF
  chmod 600 "$APP_HOME/.env"
fi
ok "config.json e .env prontos"

# 5) LaunchAgent -------------------------------------------------------------
say "Instalando o servico (sobe no login e reinicia se cair)"
mkdir -p "$HOME/Library/LaunchAgents"
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>WorkingDirectory</key><string>$REPO_DIR/server</string>
  <key>ProgramArguments</key>
  <array>
    <string>/bin/bash</string>
    <string>-lc</string>
    <string>exec "$PYTHON_BIN" -m ableton_chat serve >> "$APP_HOME/logs/server.log" 2>&1</string>
  </array>
  <key>EnvironmentVariables</key>
  <dict>
    <key>ABLETON_CHAT_HOME</key><string>$APP_HOME</string>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>$APP_HOME/logs/launchd.out.log</string>
  <key>StandardErrorPath</key><string>$APP_HOME/logs/launchd.err.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$UID" "$PLIST"
ok "servico carregado ($LABEL)"

# 6) espera o health ---------------------------------------------------------
UP=0
for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$PORT/api/health" >/dev/null 2>&1; then UP=1; break; fi
  sleep 0.4
done
if [ "$UP" = 1 ]; then
  ok "servidor no ar: http://127.0.0.1:$PORT"
else
  warn "servidor ainda nao respondeu; veja $APP_HOME/logs/server.log"
fi

cat <<EOF

────────────────────────────────────────────────────────────
PRÓXIMO PASSO (uma vez só, dentro do Ableton Live 12):

  1. Reinicie o Live.
  2. Settings › Link, Tempo & MIDI › MIDI › Control Surface: escolha
     "AbletonMCP" numa linha vazia e deixe Input e Output em None.
     (a barra de status deve mostrar "AbletonMCP: Listening … on port 9877")
  3. Abra a janela de chat:
     a) DENTRO do Live (precisa de Max for Live, que vem no Live 12 Suite):
        abra device/AbletonChat.maxpat no Max e salve como Max for Live
        MIDI Effect Device (File › Save As… › .amxd), arraste pra qualquer track.
        Ou crie um Max MIDI Effect novo e monte 3 objetos:
          [loadbang] → [open http://127.0.0.1:$PORT/]  → [jweb]
     b) FORA do Live (funciona em qualquer versão):
        $REPO_DIR/scripts/open-browser.sh   (janela de app do Chrome)

  Diagnóstico a qualquer momento:  $REPO_DIR/scripts/doctor.sh
  Logs:                            $APP_HOME/logs/
────────────────────────────────────────────────────────────
EOF
