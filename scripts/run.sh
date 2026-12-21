#!/usr/bin/env bash
# Roda o servidor em primeiro plano (debug: ve logs no terminal).
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR/server"
exec "${PYTHON_BIN:-python3}" -m ableton_chat serve "$@"
