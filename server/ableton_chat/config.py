"""Configuracao do ableton-chat.

Tudo mora em %USERPROFILE%\.ableton-chat\ (ou %ABLETON_CHAT_HOME%):
  config.json   ajustes (este modulo escreve os defaults na primeira execucao)
  .env          segredos: ANTHROPIC_API_KEY, HERMES_API_KEY (nunca no config.json)
  logs/         server.log, mcp.log
  sessions.json historico das conversas
  mcp.json      config MCP que o Claude Code CLI recebe via --mcp-config
"""
from __future__ import annotations

import copy
import json
import os
import shutil
from pathlib import Path

APP_DIR = Path(os.environ.get("ABLETON_CHAT_HOME") or (Path.home() / ".ableton-chat"))

DEFAULTS = {
    "host": "127.0.0.1",
    "port": 8790,
    "default_brain": "claude",
    "mcp": {
        "name": "ableton",
        "command": "uvx",
        "args": ["mcp-server-ableton-live@2.0.1"],
    },
    "claude": {
        "bin": "claude",
        "model": "",
        "allowed_tools": ["mcp__ableton"],
        "extra_args": [],
        "timeout_s": 900,
    },
    "anthropic": {
        "base_url": "https://api.anthropic.com",
        "model": "claude-sonnet-5",
        "max_tokens": 8000,
        "max_tool_rounds": 12,
        "timeout_s": 180,
    },
    "hermes": {
        "base_url": "http://127.0.0.1:8642",
        "model": "hermes",
        "timeout_s": 240,
        "max_tool_rounds": 5,
        "tools": "core",
    },
}

# Subconjunto curado para o protocolo de tools por texto (modo Hermes): cobre
# ler o set, criar/editar tracks, clips, notas, devices e transporte sem
# estourar o prompt com os ~73 schemas completos.
HERMES_CORE_TOOLS = [
    "describe_capabilities", "get_session_snapshot", "get_session_info", "get_track_info",
    "create_track", "set_track_settings", "delete_track",
    "create_clip", "get_clip_info", "get_clip_notes", "read_clip_notation",
    "write_clip_notation", "edit_notes", "set_clip_settings", "clip_playback", "delete_clip",
    "manage_scene", "transport", "set_session_settings", "create_locator",
    "describe_device", "get_device_parameters", "set_device_parameter", "insert_device",
    "load_browser_item", "browse_library", "search_browser",
    "generate_drums", "generate_bass", "generate_chords", "generate_melody",
    "setup_session", "apply_recipe", "batch_commands", "save_set",
]

ENV_OVERRIDES = {
    "ABLETON_CHAT_PORT": ("port", int),
    "ABLETON_CHAT_HOST": ("host", str),
    "ABLETON_CHAT_DEFAULT_BRAIN": ("default_brain", str),
    "HERMES_API_URL": ("hermes.base_url", str),
    "HERMES_API_MODEL": ("hermes.model", str),
    "ANTHROPIC_MODEL": ("anthropic.model", str),
}


def _deep_merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(out.get(key), dict):
            out[key] = _deep_merge(out[key], value)
        else:
            out[key] = value
    return out


def ensure_app_dir() -> Path:
    for sub in ("", "logs"):
        (APP_DIR / sub).mkdir(parents=True, exist_ok=True)
    return APP_DIR


def load_env(env_file: Path | None = None) -> None:
    """Le ~/.ableton-chat/.env e injeta no os.environ (sem sobrescrever)."""
    env_file = env_file or (APP_DIR / ".env")
    if not env_file.exists():
        return
    try:
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip('"').strip("'")
            if key and key not in os.environ:
                os.environ[key] = value
    except OSError:
        pass


def _set_path(cfg: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    node = cfg
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def load_config() -> dict:
    ensure_app_dir()
    load_env()
    path = APP_DIR / "config.json"
    user_cfg: dict = {}
    if path.exists():
        try:
            user_cfg = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            user_cfg = {}
    cfg = _deep_merge(DEFAULTS, user_cfg)
    if not path.exists():
        try:
            path.write_text(json.dumps(DEFAULTS, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        except OSError:
            pass
    for env_name, (dotted, cast) in ENV_OVERRIDES.items():
        raw = os.environ.get(env_name)
        if raw:
            try:
                _set_path(cfg, dotted, cast(raw))
            except ValueError:
                pass
    return cfg


def secret(name: str, cfg_key: str | None = None, cfg: dict | None = None) -> str:
    """Le um segredo do ambiente; opcionalmente tambem do config.json."""
    value = os.environ.get(name, "")
    if not value and cfg is not None and cfg_key:
        node = cfg
        for part in cfg_key.split("."):
            node = node.get(part, {}) if isinstance(node, dict) else {}
        value = node if isinstance(node, str) else ""
    return value


def resolve_bin(name: str) -> str:
    """Caminho completo de um executavel no PATH (no Windows acha .exe/.cmd).

    subprocess no Windows nao procura .cmd/.bat sozinho (ex.: o `claude.cmd`
    que o npm instala), entao sempre resolvemos antes de chamar.
    """
    if not name:
        return name
    return shutil.which(name) or name
