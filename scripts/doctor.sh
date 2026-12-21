#!/usr/bin/env bash
# Diagnostico: dependencias, ponte do Live, chaves, e (se o Live estiver aberto) MCP.
set -euo pipefail
REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_DIR/server"
exec "${PYTHON_BIN:-python3}" -m ableton_chat doctor "$@"
