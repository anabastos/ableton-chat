#!/usr/bin/env bash
# Abre a janela de chat como "app" do Chrome (funciona sem Max for Live).
set -euo pipefail
PORT="${ABLETON_CHAT_PORT:-8790}"
URL="http://127.0.0.1:${PORT}/"
if [ -d "/Applications/Google Chrome.app" ]; then
  open -na "Google Chrome" --args --app="$URL" --window-size=460,720
elif [ -d "/Applications/Brave Browser.app" ]; then
  open -na "Brave Browser" --args --app="$URL" --window-size=460,720
else
  open "$URL"
fi
