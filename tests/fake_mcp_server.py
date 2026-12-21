"""Servidor MCP falso (stdio) para os testes: simula o mcp-server-ableton-live."""
import json
import os
import sys

TOOLS = [
    {"name": "get_session_snapshot", "description": "Snapshot da sessao Live", "inputSchema": {"type": "object", "properties": {}}},
    {"name": "create_track", "description": "Cria uma track MIDI", "inputSchema": {"type": "object", "properties": {"name": {"type": "string"}, "track_type": {"type": "string"}}, "required": ["name"]}},
    {"name": "write_clip_notation", "description": "Escreve notas por notacao bar|beat", "inputSchema": {"type": "object", "properties": {"track_index": {"type": "integer"}, "clip_index": {"type": "integer"}, "notation": {"type": "string"}}, "required": ["track_index", "clip_index", "notation"]}},
]

SNAPSHOT = {"tempo": 128, "tracks": ["Kick", "Bass"], "playing": False}


def log_call(entry):
    path = os.environ.get("FAKE_MCP_LOG")
    if path:
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")


def respond(msg_id, result):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "result": result}) + "\n")
    sys.stdout.flush()


def respond_error(msg_id, message):
    sys.stdout.write(json.dumps({"jsonrpc": "2.0", "id": msg_id, "error": {"code": -32000, "message": message}}) + "\n")
    sys.stdout.flush()


def handle_call(msg_id, name, arguments):
    log_call({"tool": name, "arguments": arguments})
    if name == "get_session_snapshot":
        respond(msg_id, {"content": [{"type": "text", "text": json.dumps(SNAPSHOT)}], "isError": False})
    elif name == "create_track":
        if not arguments.get("name"):
            respond(msg_id, {"content": [{"type": "text", "text": "ERRO: name obrigatorio"}], "isError": True})
        else:
            respond(msg_id, {"content": [{"type": "text", "text": f"track criada: {arguments['name']}"}], "isError": False})
    elif name == "write_clip_notation":
        respond(msg_id, {"content": [{"type": "text", "text": f"notas escritas em {arguments.get('track_index')}/{arguments.get('clip_index')}"}], "isError": False})
    else:
        respond_error(msg_id, f"ferramenta desconhecida: {name}")


def main():
    for raw in sys.stdin:
        raw = raw.strip()
        if not raw:
            continue
        try:
            msg = json.loads(raw)
        except ValueError:
            continue
        method = msg.get("method")
        msg_id = msg.get("id")
        if method == "initialize":
            respond(msg_id, {"protocolVersion": msg["params"].get("protocolVersion", "2025-06-18"),
                             "capabilities": {"tools": {}},
                             "serverInfo": {"name": "fake-ableton", "version": "0.1.0"}})
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            respond(msg_id, {"tools": TOOLS})
        elif method == "tools/call":
            params = msg.get("params") or {}
            handle_call(msg_id, params.get("name", ""), params.get("arguments") or {})
        elif msg_id is not None:
            respond_error(msg_id, f"metodo desconhecido: {method}")


if __name__ == "__main__":
    main()
