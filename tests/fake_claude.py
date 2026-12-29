#!/usr/bin/env python3
"""CLI `claude` falsa para os testes: emite stream-json no formato do Claude Code."""
import json
import os
import sys

SESSION_ID = "11111111-2222-3333-4444-555555555555"


def emit(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def main():
    argv = sys.argv[1:]
    log_path = os.environ.get("FAKE_CLAUDE_LOG")
    if log_path:
        with open(log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(argv) + "\n")

    # o ableton-chat manda a mensagem pelo stdin (`claude -p` sem argumento)
    if len(argv) > 1 and argv[0] == "-p" and not argv[1].startswith("--"):
        prompt = argv[1]
    else:
        prompt = sys.stdin.read().strip()
    resumed = "--resume" in argv
    mode = os.environ.get("FAKE_CLAUDE_MODE", "ok")

    if mode == "crash":
        sys.stderr.write("boom: credenciais invalidas\n")
        raise SystemExit(3)

    emit({"type": "system", "subtype": "init", "session_id": SESSION_ID, "tools": ["mcp__ableton__get_session_snapshot"]})

    if not resumed:
        emit({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "Deixa eu olhar a sessao."},
            {"type": "tool_use", "id": "tu_1", "name": "mcp__ableton__get_session_snapshot", "input": {}},
        ]}})
        emit({"type": "user", "message": {"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": "tu_1", "content": [{"type": "text", "text": "{\"tempo\": 128, \"tracks\": [\"Kick\", \"Bass\"]}"}]},
        ]}})
        emit({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": "A sessao esta em 128 BPM com 2 tracks: Kick e Bass."},
        ]}})
        final = "A sessao esta em 128 BPM com 2 tracks: Kick e Bass."
    else:
        emit({"type": "assistant", "message": {"role": "assistant", "content": [
            {"type": "text", "text": f"Continuando: {prompt}"},
        ]}})
        final = f"Continuando: {prompt}"

    emit({"type": "result", "subtype": "success", "is_error": False, "result": final,
          "session_id": SESSION_ID, "num_turns": 2})


if __name__ == "__main__":
    main()
