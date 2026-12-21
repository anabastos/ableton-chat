import json
import os
import sys
import unittest
from pathlib import Path

import harness

harness.import_app()
from ableton_chat.mcp import MCPClient, MCPError  # noqa: E402


class MCPClientTest(unittest.TestCase):
    def setUp(self):
        self.td = harness.temp_dir()
        self.log = Path(self.td.name) / "calls.jsonl"

    def tearDown(self):
        self.td.cleanup()

    def _client(self):
        return MCPClient(sys.executable, [str(harness.FAKE_MCP)], env={"FAKE_MCP_LOG": str(self.log)})

    def test_handshake_list_and_call(self):
        client = self._client()
        try:
            names = [t["name"] for t in client.list_tools()]
            self.assertIn("get_session_snapshot", names)
            self.assertIn("create_track", names)

            snap = client.call_tool("get_session_snapshot")
            self.assertIn('"tempo": 128', snap)

            created = client.call_tool("create_track", {"name": "Drums", "track_type": "midi"})
            self.assertIn("Drums", created)

            calls = [json.loads(line) for line in self.log.read_text().splitlines()]
            self.assertEqual(calls[1], {"tool": "create_track",
                                        "arguments": {"name": "Drums", "track_type": "midi"}})
        finally:
            client.close()

    def test_is_error_becomes_exception(self):
        client = self._client()
        try:
            with self.assertRaises(MCPError) as ctx:
                client.call_tool("create_track", {})
            self.assertIn("name obrigatorio", str(ctx.exception))
        finally:
            client.close()

    def test_unknown_tool_is_error(self):
        client = self._client()
        try:
            with self.assertRaises(MCPError):
                client.call_tool("ferramenta_que_nao_existe")
        finally:
            client.close()

    def test_restarts_if_process_dies(self):
        client = self._client()
        try:
            client.list_tools()
            client._proc.kill()
            client._proc.wait(timeout=5)
            client._proc = None  # simula morte detectada
            client._tools = None
            snap = client.call_tool("get_session_snapshot")
            self.assertIn("128", snap)
        finally:
            client.close()


if __name__ == "__main__":
    unittest.main()
