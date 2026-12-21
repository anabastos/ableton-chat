import json
import os
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from pathlib import Path

import harness

harness.import_app()
from ableton_chat import web as webmod  # noqa: E402
from ableton_chat.store import SessionStore  # noqa: E402


class WebServerTest(unittest.TestCase):
    def setUp(self):
        os.chmod(harness.FAKE_CLAUDE, 0o755)
        os.environ.pop("FAKE_CLAUDE_MODE", None)
        self.td = harness.temp_dir()
        self.app_dir = Path(self.td.name)
        self.app_dir.joinpath("logs").mkdir(exist_ok=True)
        self.cfg = harness.base_config()
        self._old_app_dir = webmod.APP_DIR
        webmod.APP_DIR = self.app_dir  # mcp.json/sessions.json do teste ficam aqui
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), webmod.Handler)
        self.httpd.daemon_threads = True
        self.httpd.cfg = self.cfg
        self.httpd.store = SessionStore(self.app_dir / "sessions.json")
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        webmod.APP_DIR = self._old_app_dir
        self.td.cleanup()

    def url(self, path):
        return f"http://127.0.0.1:{self.port}{path}"

    def test_index_serves_ui(self):
        with urllib.request.urlopen(self.url("/"), timeout=5) as resp:
            html = resp.read().decode("utf-8")
        self.assertIn("Ableton Chat", html)
        self.assertIn("/api/chat", html)

    def test_health_shape(self):
        with urllib.request.urlopen(self.url("/api/health"), timeout=5) as resp:
            data = json.loads(resp.read())
        self.assertTrue(data["ok"])
        self.assertIn("live", data)
        self.assertTrue(data["brains"]["claude"]["available"])
        self.assertIn("hermes", data["brains"])
        self.assertIn("anthropic", data["brains"])

    def test_chat_stream_history_and_reset(self):
        body = json.dumps({"brain": "claude", "message": "qual o BPM?", "session": "default"}).encode()
        req = urllib.request.Request(self.url("/api/chat"), data=body,
                                     headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(req, timeout=60) as resp:
            self.assertIn("text/event-stream", resp.headers.get("Content-Type", ""))
            raw = resp.read().decode("utf-8")

        events = []
        for frame in raw.split("\n\n"):
            for line in frame.split("\n"):
                if line.startswith("data:"):
                    events.append(json.loads(line[5:].strip()))
        types = [e["type"] for e in events]
        self.assertIn("start", types)
        self.assertIn("tool_call", types)
        self.assertIn("done", types)
        done = [e for e in events if e["type"] == "done"][0]
        self.assertIn("128 BPM", done["text"])

        with urllib.request.urlopen(self.url("/api/history?session=default"), timeout=5) as resp:
            history = json.loads(resp.read())
        self.assertEqual([m["role"] for m in history["messages"]], ["user", "assistant"])
        self.assertEqual(history["messages"][0]["text"], "qual o BPM?")
        self.assertEqual(history["brain"], "claude")

        reset = urllib.request.Request(self.url("/api/reset"),
                                       data=json.dumps({"session": "default"}).encode(),
                                       headers={"Content-Type": "application/json"}, method="POST")
        with urllib.request.urlopen(reset, timeout=5) as resp:
            self.assertTrue(json.loads(resp.read())["ok"])
        with urllib.request.urlopen(self.url("/api/history?session=default"), timeout=5) as resp:
            self.assertEqual(json.loads(resp.read())["messages"], [])

    def test_empty_message_rejected(self):
        req = urllib.request.Request(self.url("/api/chat"), data=b'{"message":"  "}',
                                     headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 400)

    def test_unknown_brain_rejected(self):
        req = urllib.request.Request(self.url("/api/chat"),
                                     data=b'{"message":"oi","brain":"inexistente"}',
                                     headers={"Content-Type": "application/json"}, method="POST")
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=10)
        self.assertEqual(ctx.exception.code, 400)


if __name__ == "__main__":
    unittest.main()
