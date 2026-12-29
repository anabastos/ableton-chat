"""CLI do ableton-chat: `serve`, `doctor`, `ask`."""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from . import __version__
from .config import APP_DIR, load_config, secret


def _redirect_output_if_windowless() -> None:
    """Sob pythonw.exe (servico do Agendador de Tarefas) nao ha console:
    manda stdout/stderr para logs/server.log."""
    if sys.stdout is not None and sys.stderr is not None:
        return
    log = open(APP_DIR / "logs" / "server.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = sys.stdout or log
    sys.stderr = sys.stderr or log


def cmd_serve(args) -> int:
    from .web import serve

    cfg = load_config()
    _redirect_output_if_windowless()
    serve(cfg, host=args.host, port=args.port)
    return 0


def cmd_ask(args) -> int:
    from .brains import make_brain
    from .store import SessionStore

    cfg = load_config()
    store = SessionStore(APP_DIR / "sessions.json")
    session_id = args.session or "default"
    session = store.get(session_id)
    brain = make_brain(args.brain, cfg, APP_DIR)
    if not args.quiet:
        print(f"[{brain.name}] {args.message}", flush=True)
    final = ""
    try:
        for event in brain.stream(session, args.message):
            etype = event.get("type")
            if etype == "text" and not args.quiet:
                print(event.get("delta", ""), flush=True)
            elif etype == "tool_call":
                print(f"  -> {event.get('name')} {json.dumps(event.get('input') or {}, ensure_ascii=False)[:160]}",
                      flush=True)
            elif etype == "tool_result":
                print(f"  <- {event.get('name')}: {(event.get('preview') or '').splitlines()[0][:160]}",
                      flush=True)
            elif etype == "done":
                final = event.get("text") or final
            elif etype == "error":
                print(f"ERRO: {event.get('message')}", file=sys.stderr, flush=True)
                store.update_state(session_id)
                return 1
    finally:
        store.update_state(session_id)
    if args.quiet:
        print(final)
    return 0


def _check(label: str, ok: bool, detail: str = "") -> bool:
    mark = "ok  " if ok else "FALTA"
    print(f"[{mark}] {label}{(' — ' + detail) if detail else ''}")
    return ok


def cmd_doctor(args) -> int:
    cfg = load_config()
    print(f"ableton-chat {__version__} — diagnostico\n")
    _check("pasta de dados", APP_DIR.exists(), str(APP_DIR))
    _check("config.json", (APP_DIR / "config.json").exists(), str(APP_DIR / "config.json"))

    claude_bin = cfg["claude"].get("bin") or "claude"
    claude_path = shutil.which(claude_bin)
    claude_version = ""
    if claude_path:
        try:
            claude_version = subprocess.run(
                [claude_path, "--version"], capture_output=True, text=True, timeout=20
            ).stdout.strip()
        except Exception:
            claude_version = ""
    _check("Claude Code CLI", bool(claude_path), f"{claude_path} {claude_version}".strip() or "instale o Claude Code: irm https://claude.ai/install.ps1 | iex")

    uvx_path = shutil.which("uvx") or shutil.which("uv")
    _check("uvx (para o MCP server do Ableton)", bool(uvx_path), uvx_path or 'powershell -c "irm https://astral.sh/uv/install.ps1 | iex"')

    host = os.environ.get("ABLETON_HOST", "127.0.0.1")
    port = int(os.environ.get("ABLETON_PORT", "9877"))
    live_open = False
    try:
        import socket

        with socket.create_connection((host, port), timeout=1.0):
            live_open = True
    except OSError:
        live_open = False
    _check(f"Live ouvindo em {host}:{port}",
           live_open, "Live aberto + Control Surface 'AbletonMCP' selecionada" if live_open
           else "abra o Live e selecione AbletonMCP em Options > Settings > Link, Tempo & MIDI")

    if args.mcp or live_open:
        print("\nTestando o servidor MCP (uma chamada de rede)...")
        try:
            from .mcp import get_client

            client = get_client(cfg, log_path=str(APP_DIR / "logs" / "mcp.log"))
            tools = client.list_tools()
            _check("servidor MCP respondeu", True, f"{len(tools)} ferramentas")
            if live_open:
                try:
                    snap = client.call_tool("get_session_snapshot", {})
                    _check("get_session_snapshot", True, f"{len(snap)} chars")
                except Exception as exc:
                    _check("get_session_snapshot", False, str(exc)[:200])
        except Exception as exc:
            _check("servidor MCP", False, str(exc)[:200])

    print()
    _check("ANTHROPIC_API_KEY (modo anthropic)", bool(secret("ANTHROPIC_API_KEY", "anthropic.api_key", cfg)),
           "opcional: o modo claude usa o login do Claude Code")
    hermes_key = secret("HERMES_API_KEY", "hermes.api_key", cfg)
    hermes_base = (cfg["hermes"].get("base_url") or "").rstrip("/")
    _check("Hermes (modo hermes)", bool(hermes_base and hermes_key), f"{hermes_base} (chave {'ok' if hermes_key else 'ausente'})")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ableton-chat", description="Janela de chat para o Ableton Live")
    parser.add_argument("--version", action="version", version=__version__)
    sub = parser.add_subparsers(dest="command")

    p_serve = sub.add_parser("serve", help="roda o servidor local (UI + API)")
    p_serve.add_argument("--host", default=None)
    p_serve.add_argument("--port", type=int, default=None)
    p_serve.set_defaults(func=cmd_serve)

    p_ask = sub.add_parser("ask", help="manda uma mensagem pelo terminal (sem a UI)")
    p_ask.add_argument("message")
    p_ask.add_argument("--brain", default=None, choices=["claude", "hermes", "anthropic"])
    p_ask.add_argument("--session", default="cli")
    p_ask.add_argument("--quiet", action="store_true")
    p_ask.set_defaults(func=cmd_ask)

    p_doc = sub.add_parser("doctor", help="checa dependencias, ponte do Live e chaves")
    p_doc.add_argument("--mcp", action="store_true", help="testa o servidor MCP mesmo com o Live fechado")
    p_doc.set_defaults(func=cmd_doctor)

    args = parser.parse_args(argv)
    if not getattr(args, "func", None):
        parser.print_help()
        return 2
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
