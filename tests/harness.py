"""Utilidades comuns dos testes (sem dependencias externas)."""
import json
import os
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
REPO_DIR = TESTS_DIR.parent
SERVER_DIR = REPO_DIR / "server"
FAKE_MCP = TESTS_DIR / "fake_mcp_server.py"
FAKE_CLAUDE = TESTS_DIR / "fake_claude.py"

if str(SERVER_DIR) not in sys.path:
    sys.path.insert(0, str(SERVER_DIR))


def fake_claude_bin() -> str:
    """No Windows um .py nao e executavel: cria um .cmd que chama o Python atual."""
    if os.name != "nt":
        return str(FAKE_CLAUDE)
    wrapper = Path(tempfile.gettempdir()) / "ableton-chat-fake-claude.cmd"
    wrapper.write_text(f'@"{sys.executable}" "{FAKE_CLAUDE}" %*\r\n', encoding="utf-8")
    return str(wrapper)


def import_app():
    sys.path.insert(0, str(SERVER_DIR))


def base_config(**overrides):
    import_app()
    from ableton_chat.config import DEFAULTS, _deep_merge

    cfg = _deep_merge(DEFAULTS, {})
    cfg["mcp"] = {"name": "ableton", "command": sys.executable, "args": [str(FAKE_MCP)]}
    cfg["claude"]["bin"] = fake_claude_bin()
    return _deep_merge(cfg, overrides)


def temp_dir(prefix="ableton-chat-test-"):
    td = tempfile.TemporaryDirectory(prefix=prefix)
    return td


class FakeHTTPServer:
    """Servidor HTTP local que delega cada POST/GET para `handler(body, path, headers)`.

    handler devolve (status, dict) ou (status, raw_bytes, content_type).
    """

    def __init__(self, handler):
        self.requests = []
        self._handler = handler
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def _do(self):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw.decode("utf-8")) if raw else {}
                except ValueError:
                    body = raw.decode("utf-8", "replace")
                outer.requests.append({"method": self.command, "path": self.path, "body": body,
                                       "headers": {k.lower(): v for k, v in self.headers.items()}})
                result = outer._handler(body, self.path, dict(self.headers), len(outer.requests))
                if len(result) == 2:
                    status, payload = result
                    data = json.dumps(payload).encode("utf-8")
                    ctype = "application/json"
                else:
                    status, data, ctype = result
                    if isinstance(data, str):
                        data = data.encode("utf-8")
                self.send_response(status)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            do_GET = _do
            do_POST = _do

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self):
        self.thread.start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def collect(events):
    out = {"text": "", "tool_calls": [], "tool_results": [], "done": None, "errors": [], "sessions": []}
    for ev in events:
        t = ev.get("type")
        if t == "text":
            out["text"] += ev.get("delta", "")
        elif t == "tool_call":
            out["tool_calls"].append((ev.get("name"), ev.get("input")))
        elif t == "tool_result":
            out["tool_results"].append((ev.get("name"), ev.get("preview")))
        elif t == "done":
            out["done"] = ev
        elif t == "error":
            out["errors"].append(ev.get("message"))
        elif t == "session":
            out["sessions"].append(ev.get("session_id"))
    return out
