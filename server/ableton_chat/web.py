"""Servidor HTTP local: serve a UI de chat e transmite os eventos por SSE."""
from __future__ import annotations

import json
import os
import shutil
import socket
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__
from .brains import make_brain
from .config import APP_DIR, secret
from .store import SessionStore

UI_DIR = Path(__file__).resolve().parent.parent / "ui"

_SESSION_LOCKS: dict[str, threading.Lock] = {}
_SESSION_LOCKS_GUARD = threading.Lock()


def _session_lock(session_id: str) -> threading.Lock:
    with _SESSION_LOCKS_GUARD:
        return _SESSION_LOCKS.setdefault(session_id, threading.Lock())


def _tcp_open(host: str, port: int, timeout: float = 0.5) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def build_health(cfg: dict) -> dict:
    host = os.environ.get("ABLETON_HOST", "localhost")
    try:
        port = int(os.environ.get("ABLETON_PORT", "9877"))
    except ValueError:
        port = 9877
    live = _tcp_open(host, port)

    claude_bin = cfg["claude"].get("bin") or "claude"
    claude_path = shutil.which(claude_bin)

    hermes_base = (cfg["hermes"].get("base_url") or "").rstrip("/")
    hermes_key = secret("HERMES_API_KEY", "hermes.api_key", cfg)
    hermes_reachable = None
    if hermes_base:
        headers = {"Authorization": f"Bearer {hermes_key}"} if hermes_key else {}
        try:
            req = urllib.request.Request(hermes_base + "/v1/health", headers=headers)
            with urllib.request.urlopen(req, timeout=2.0) as resp:
                hermes_reachable = resp.status == 200
        except (urllib.error.URLError, OSError):
            hermes_reachable = False

    return {
        "ok": True,
        "version": __version__,
        "live": live,
        "live_target": f"{host}:{port}",
        "default_brain": cfg.get("default_brain", "claude"),
        "brains": {
            "claude": {"available": bool(claude_path), "path": claude_path or ""},
            "hermes": {"available": bool(hermes_base), "reachable": hermes_reachable,
                       "base_url": hermes_base, "has_key": bool(hermes_key)},
            "anthropic": {"available": bool(secret("ANTHROPIC_API_KEY", "anthropic.api_key", cfg))},
        },
    }


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = f"ableton-chat/{__version__}"

    # ------------------------------------------------------------------ helpers
    def _send_json(self, status: int, payload: dict) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path, content_type: str) -> None:
        if not path.exists():
            self._send_json(404, {"error": "nao encontrado"})
            return
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, fmt, *args):  # log curto no stderr do processo
        print(f"[web] {self.address_string()} {fmt % args}", flush=True)

    # ------------------------------------------------------------------ GET
    def do_GET(self):
        parsed = urlparse(self.path)
        route = parsed.path
        if route in ("/", "/index.html"):
            self._send_file(UI_DIR / "index.html", "text/html; charset=utf-8")
        elif route == "/api/health":
            self._send_json(200, build_health(self.server.cfg))
        elif route == "/api/history":
            query = parse_qs(parsed.query)
            session_id = (query.get("session") or ["default"])[0]
            session = self.server.store.get(session_id)
            self._send_json(200, {"session": session_id,
                                  "messages": session.get("messages", []),
                                  "brain": session.get("last_brain")})
        else:
            self._send_json(404, {"error": "rota desconhecida"})

    # ------------------------------------------------------------------ POST
    def do_POST(self):
        parsed = urlparse(self.path)
        route = parsed.path
        try:
            length = int(self.headers.get("Content-Length") or 0)
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, UnicodeDecodeError):
            self._send_json(400, {"error": "JSON invalido"})
            return

        if route == "/api/reset":
            session_id = body.get("session") or "default"
            self.server.store.reset(session_id)
            self._send_json(200, {"ok": True})
            return

        if route == "/api/chat":
            self._handle_chat(body)
            return

        self._send_json(404, {"error": "rota desconhecida"})

    def _handle_chat(self, body: dict) -> None:
        cfg = self.server.cfg
        message = (body.get("message") or "").strip()
        brain_name = (body.get("brain") or cfg.get("default_brain") or "claude").lower()
        session_id = body.get("session") or "default"
        if not message:
            self._send_json(400, {"error": "mensagem vazia"})
            return

        lock = _session_lock(session_id)
        if not lock.acquire(blocking=False):
            self._send_json(409, {"error": "o chat ainda esta respondendo a mensagem anterior"})
            return

        try:
            brain = make_brain(brain_name, cfg, APP_DIR)
        except Exception as exc:
            lock.release()
            self._send_json(400, {"error": str(exc)})
            return

        store: SessionStore = self.server.store
        store.append(session_id, "user", message)
        store.update_state(session_id, last_brain=brain_name)
        session = store.get(session_id)

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()

        def send(event: dict) -> None:
            chunk = f"data: {json.dumps(event, ensure_ascii=False)}\n\n".encode("utf-8")
            self.wfile.write(chunk)
            self.wfile.flush()

        final_text = ""
        try:
            send({"type": "start", "brain": brain_name})
            try:
                for event in brain.stream(session, message):
                    if event.get("type") == "done":
                        final_text = event.get("text") or final_text
                    send(event)
            except Exception as exc:  # falha inesperada do cerebro
                send({"type": "error", "message": f"erro interno: {exc}"})
        except (BrokenPipeError, ConnectionResetError):
            pass  # a janela fechou no meio; a resposta ja foi executada no Live
        finally:
            if final_text:
                store.append(session_id, "assistant", final_text)
            store.update_state(session_id)
            try:
                self.wfile.flush()
                self.close_connection = True
            except OSError:
                pass
            lock.release()


def serve(cfg: dict, host: str | None = None, port: int | None = None) -> None:
    host = host or cfg.get("host", "127.0.0.1")
    port = int(port or cfg.get("port", 8790))
    httpd = ThreadingHTTPServer((host, port), Handler)
    httpd.daemon_threads = True
    httpd.cfg = cfg
    httpd.store = SessionStore(APP_DIR / "sessions.json")
    print(f"[ableton-chat] ouvindo em http://{host}:{port} (cerebro padrao: {cfg.get('default_brain')})", flush=True)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()
