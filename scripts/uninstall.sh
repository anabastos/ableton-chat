#!/usr/bin/env bash
# Remove o servico e (opcionalmente) os dados em ~/.ableton-chat.
set -euo pipefail
APP_HOME="${ABLETON_CHAT_HOME:-$HOME/.ableton-chat}"
LABEL="co.portellolabs.abletonchat"
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
launchctl bootout "gui/$UID/$LABEL" 2>/dev/null || true
rm -f "$PLIST"
echo "servico removido. Dados em $APP_HOME ficaram (apague a mao se quiser). Remote Script do Live: apague Remote Scripts/AbletonMCP da User Library."
