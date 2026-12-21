import json
import os
import sys
import unittest
from pathlib import Path

import harness

harness.import_app()
from ableton_chat import brains  # noqa: E402
from ableton_chat.mcp import MCPClient  # noqa: E402

CLAUDE_SESSION = "11111111-2222-3333-4444-555555555555"


def fake_mcp():
    return MCPClient(sys.executable, [str(harness.FAKE_MCP)])


class ClaudeCodeBrainTest(unittest.TestCase):
    def setUp(self):
        os.chmod(harness.FAKE_CLAUDE, 0o755)
        self.td = harness.temp_dir()
        self.app_dir = Path(self.td.name)
        self.app_dir.joinpath("logs").mkdir(exist_ok=True)
        self.log = self.app_dir / "claude_calls.jsonl"
        os.environ["FAKE_CLAUDE_LOG"] = str(self.log)
        os.environ.pop("FAKE_CLAUDE_MODE", None)

    def tearDown(self):
        self.td.cleanup()
        os.environ.pop("FAKE_CLAUDE_LOG", None)
        os.environ.pop("FAKE_CLAUDE_MODE", None)

    def test_first_turn_events_and_resume(self):
        cfg = harness.base_config()
        brain = brains.ClaudeCodeBrain(cfg, self.app_dir)
        session = {}

        events = list(brain.stream(session, "qual o BPM?"))
        result = harness.collect(events)
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["sessions"], [CLAUDE_SESSION])
        self.assertEqual(result["tool_calls"], [("mcp__ableton__get_session_snapshot", {})])
        self.assertEqual(len(result["tool_results"]), 1)
        self.assertIn("128 BPM", result["done"]["text"])
        self.assertIn("Deixa eu olhar", result["text"])
        self.assertEqual(session["claude_session_id"], CLAUDE_SESSION)
        self.assertFalse(result["done"]["is_error"])

        # segunda mensagem continua a mesma sessao
        events2 = list(brain.stream(session, "e as tracks?"))
        result2 = harness.collect(events2)
        self.assertIn("Continuando", result2["done"]["text"])

        argv_lines = [json.loads(line) for line in self.log.read_text().splitlines()]
        self.assertEqual(len(argv_lines), 2)
        first, second = argv_lines
        self.assertNotIn("--resume", first)
        self.assertIn("--output-format", first)
        self.assertEqual(first[first.index("--output-format") + 1], "stream-json")
        self.assertIn("--mcp-config", first)
        self.assertIn("mcp__ableton", first)
        self.assertIn("--resume", second)
        self.assertEqual(second[second.index("--resume") + 1], CLAUDE_SESSION)

        # mcp.json escrito com o servidor configurado
        mcp_cfg = json.loads((self.app_dir / "mcp.json").read_text())
        self.assertIn("ableton", mcp_cfg["mcpServers"])
        self.assertEqual(mcp_cfg["mcpServers"]["ableton"]["args"], [str(harness.FAKE_MCP)])

    def test_crash_yields_error(self):
        os.environ["FAKE_CLAUDE_MODE"] = "crash"
        cfg = harness.base_config()
        brain = brains.ClaudeCodeBrain(cfg, self.app_dir)
        result = harness.collect(list(brain.stream({}, "oi")))
        self.assertEqual(result["done"], None)
        self.assertTrue(result["errors"])
        self.assertIn("boom", result["errors"][0])
        self.assertIn("exit 3", result["errors"][0])

    def test_missing_binary_yields_helpful_error(self):
        cfg = harness.base_config()
        cfg["claude"]["bin"] = "/caminho/que/nao/existe/claude"
        brain = brains.ClaudeCodeBrain(cfg, self.app_dir)
        result = harness.collect(list(brain.stream({}, "oi")))
        self.assertTrue(result["errors"])
        self.assertIn("Claude Code", result["errors"][0])


class HermesBrainTest(unittest.TestCase):
    def tearDown(self):
        self._cleanup()

    def _cleanup(self):
        for attr in ("_server", "_client", "_td"):
            if hasattr(self, attr):
                obj = getattr(self, attr)
                try:
                    if attr == "_client":
                        obj.close()
                    elif attr == "_td":
                        obj.cleanup()
                    else:
                        obj.__exit__(None, None, None)
                except Exception:
                    pass
                delattr(self, attr)

    def test_tool_protocol_roundtrip(self):
        calls_block = (
            "Vou olhar e criar.\n```ableton_calls\n"
            '[{"tool": "get_session_snapshot", "args": {}}, '
            '{"tool": "create_track", "args": {"name": "Drums", "track_type": "midi"}}]\n```'
        )

        def handler(body, path, headers, n):
            if n == 1:
                content = calls_block
            else:
                content = "Pronto: sessao em 128 BPM, track Drums criada."
            return 200, {"choices": [{"message": {"role": "assistant", "content": content}}]}

        self._server = harness.FakeHTTPServer(handler)
        self._server.__enter__()
        self._td = harness.temp_dir()
        self._client = fake_mcp()
        cfg = harness.base_config(hermes={"base_url": self._server.url, "api_key": "k", "tools": "core"})
        os.environ["HERMES_API_KEY"] = "chave-teste"
        try:
            brain = brains.HermesBrain(cfg, Path(self._td.name), client=self._client)
            result = harness.collect(list(brain.stream({"messages": []}, "cria uma track de drums")))

            self.assertEqual(result["errors"], [])
            self.assertEqual([c[0] for c in result["tool_calls"]],
                             ["get_session_snapshot", "create_track"])
            self.assertIn("Drums", result["tool_results"][1][1] or "")
            self.assertIn("Pronto", result["done"]["text"])

            self.assertEqual(len(self._server.requests), 2)
            first_req = self._server.requests[0]
            self.assertEqual(first_req["headers"].get("authorization"), "Bearer chave-teste")
            system_prompt = first_req["body"]["messages"][0]["content"]
            self.assertIn("ableton_calls", system_prompt)
            self.assertIn("get_session_snapshot(", system_prompt)
            self.assertNotIn("inspect_als(", system_prompt)  # fora do subconjunto core
            second_messages = self._server.requests[1]["body"]["messages"]
            self.assertIn("Resultados:", second_messages[-1]["content"])
            self.assertIn("tempo", second_messages[-1]["content"])
        finally:
            os.environ.pop("HERMES_API_KEY", None)

    def test_http_error_is_reported(self):
        def handler(body, path, headers, n):
            return 401, {"error": "sem chave"}

        self._server = harness.FakeHTTPServer(handler)
        self._server.__enter__()
        self._td = harness.temp_dir()
        self._client = fake_mcp()
        cfg = harness.base_config(hermes={"base_url": self._server.url, "tools": "core"})
        brain = brains.HermesBrain(cfg, Path(self._td.name), client=self._client)
        result = harness.collect(list(brain.stream({"messages": []}, "oi")))
        self.assertTrue(result["errors"])
        self.assertIn("401", result["errors"][0])


class AnthropicBrainTest(unittest.TestCase):
    def tearDown(self):
        os.environ.pop("ANTHROPIC_API_KEY", None)
        if hasattr(self, "_client"):
            self._client.close()
        if hasattr(self, "_td"):
            self._td.cleanup()
        if hasattr(self, "_server"):
            self._server.__exit__(None, None, None)

    def test_native_tool_loop(self):
        def handler(body, path, headers, n):
            if n == 1:
                return 200, {
                    "content": [{"type": "text", "text": "Vou olhar a sessao."},
                                {"type": "tool_use", "id": "toolu_1", "name": "get_session_snapshot", "input": {}}],
                    "stop_reason": "tool_use",
                }
            return 200, {"content": [{"type": "text", "text": "Sessao em 128 BPM."}], "stop_reason": "end_turn"}

        self._server = harness.FakeHTTPServer(handler)
        self._server.__enter__()
        self._td = harness.temp_dir()
        self._client = fake_mcp()
        os.environ["ANTHROPIC_API_KEY"] = "test-key"
        cfg = harness.base_config(anthropic={"base_url": self._server.url, "model": "claude-sonnet-5"})
        brain = brains.AnthropicBrain(cfg, Path(self._td.name), client=self._client)
        session = {}
        result = harness.collect(list(brain.stream(session, "qual o BPM?")))

        self.assertEqual(result["errors"], [])
        self.assertEqual(result["tool_calls"], [("get_session_snapshot", {})])
        self.assertIn("128 BPM", result["done"]["text"])

        self.assertEqual(len(self._server.requests), 2)
        first = self._server.requests[0]
        self.assertEqual(first["path"], "/v1/messages")
        self.assertEqual(first["headers"].get("x-api-key"), "test-key")
        tool_names = [t["name"] for t in first["body"]["tools"]]
        self.assertIn("get_session_snapshot", tool_names)
        self.assertIn("input_schema", first["body"]["tools"][0])
        second_messages = self._server.requests[1]["body"]["messages"]
        tool_result_blocks = [b for b in second_messages[-1]["content"] if b.get("type") == "tool_result"]
        self.assertEqual(tool_result_blocks[0]["tool_use_id"], "toolu_1")
        self.assertIn("128", tool_result_blocks[0]["content"])
        # o estado fica na sessao para a proxima mensagem
        self.assertTrue(session.get("anthropic_messages"))

    def test_missing_key(self):
        self._td = harness.temp_dir()
        self._client = fake_mcp()
        cfg = harness.base_config(anthropic={"base_url": "http://127.0.0.1:9"})
        brain = brains.AnthropicBrain(cfg, Path(self._td.name), client=self._client)
        result = harness.collect(list(brain.stream({}, "oi")))
        self.assertTrue(result["errors"])
        self.assertIn("ANTHROPIC_API_KEY", result["errors"][0])


class ParseHermesCallsTest(unittest.TestCase):
    def test_variants(self):
        self.assertEqual(brains.parse_hermes_calls("sem bloco nenhum"), None)
        parsed = brains.parse_hermes_calls('```ableton_calls\n[{"tool":"a","args":{"x":1}}]\n```')
        self.assertEqual(parsed, [{"tool": "a", "args": {"x": 1}}])
        parsed = brains.parse_hermes_calls('```json\n[{"name":"b","arguments":{}}]\n```')
        self.assertEqual(parsed, [{"tool": "b", "args": {}}])
        parsed = brains.parse_hermes_calls('texto antes\n```\n[{"tool":"c"}]\n```\nportanto')
        self.assertEqual(parsed, [{"tool": "c", "args": {}}])
        self.assertEqual(brains.parse_hermes_calls("```ableton_calls\n[]\n```"), None)
        self.assertEqual(brains.parse_hermes_calls("```ableton_calls\n[nao json]\n```"), None)


if __name__ == "__main__":
    unittest.main()
