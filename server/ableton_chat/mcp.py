"""Cliente MCP por stdio (JSON-RPC 2.0, uma mensagem JSON por linha).

Usado pelo cerebro "anthropic" (tools nativas) e pelo cerebro "hermes"
(protocolo de tools por texto). O servidor MCP e o mcp-server-ableton-live,
que fala com o Remote Script dentro do Live na porta 9877.
"""
from __future__ import annotations

import json
import os
import queue
import subprocess
import threading
import time
from typing import Any

from . import __version__
from .config import resolve_bin

PROTOCOL_VERSION = "2025-06-18"
# no Windows, nao abre uma janela de console para cada subprocesso
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class MCPError(RuntimeError):
    pass


class MCPClient:
    def __init__(self, command: str, args: list[str] | None = None, name: str = "ableton",
                 env: dict | None = None, log_path=None, cwd: str | None = None):
        self.command = [resolve_bin(command), *(args or [])]
        self.name = name
        self._env = {**os.environ, **(env or {})}
        self._log_path = log_path
        self._cwd = cwd
        self._proc: subprocess.Popen | None = None
        self._lock = threading.RLock()
        self._next_id = 1
        self._buf = b""
        self._chunks: queue.Queue = queue.Queue()
        self._tools: list[dict] | None = None

    # ---------------------------------------------------------------- util
    def _log(self, text: str) -> None:
        if not self._log_path:
            return
        try:
            with open(self._log_path, "a", encoding="utf-8") as fh:
                fh.write(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {text}\n")
        except OSError:
            pass

    def _send(self, message: dict) -> None:
        assert self._proc and self._proc.stdin
        payload = (json.dumps(message, ensure_ascii=False) + "\n").encode("utf-8")
        try:
            self._proc.stdin.write(payload)
            self._proc.stdin.flush()
        except (BrokenPipeError, OSError) as exc:
            raise MCPError(f"servidor MCP '{self.name}' nao aceita mais dados: {exc}") from exc

    def _read_response(self, want_id: int, timeout: float) -> dict:
        deadline = time.monotonic() + timeout
        assert self._proc and self._proc.stdout
        while True:
            # mensagens completas ja no buffer?
            while b"\n" in self._buf:
                line, self._buf = self._buf.split(b"\n", 1)
                line = line.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    self._log(f"mcp non-json: {line[:200]!r}")
                    continue
                if isinstance(msg, dict) and msg.get("id") == want_id:
                    return msg
                self._log(f"mcp notification: {str(msg)[:200]}")
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise MCPError(f"timeout esperando resposta do servidor MCP '{self.name}'")
            # select() nao funciona com pipes no Windows: uma thread le o stdout
            # e entrega os pedacos numa fila (ver _pump_stdout).
            try:
                chunk = self._chunks.get(timeout=remaining)
            except queue.Empty:
                raise MCPError(f"timeout esperando resposta do servidor MCP '{self.name}'") from None
            if not chunk:
                raise MCPError(f"servidor MCP '{self.name}' encerrou a conexao")
            self._buf += chunk

    @staticmethod
    def _pump_stdout(stream, chunks: queue.Queue) -> None:
        try:
            while True:
                chunk = stream.read1(65536) if hasattr(stream, "read1") else stream.read(65536)
                if not chunk:
                    break
                chunks.put(chunk)
        except (OSError, ValueError):
            pass
        finally:
            chunks.put(b"")

    def _request(self, method: str, params: dict | None, timeout: float) -> Any:
        with self._lock:
            self._ensure_started()
            msg_id = self._next_id
            self._next_id += 1
            self._send({"jsonrpc": "2.0", "id": msg_id, "method": method, "params": params or {}})
            response = self._read_response(msg_id, timeout)
            if "error" in response and response["error"]:
                err = response["error"]
                raise MCPError(f"{method}: {err.get('message', err)}")
            return response.get("result", {})

    def _ensure_started(self) -> None:
        if self._proc and self._proc.poll() is None:
            return
        self.start()

    # ------------------------------------------------------------- publico
    def start(self) -> None:
        with self._lock:
            if self._proc and self._proc.poll() is None:
                return
            stderr_target = subprocess.DEVNULL
            if self._log_path:
                stderr_target = open(self._log_path, "ab")
            try:
                self._proc = subprocess.Popen(
                    self.command,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=stderr_target,
                    bufsize=0,
                    env=self._env,
                    cwd=self._cwd,
                    creationflags=NO_WINDOW,
                )
            except FileNotFoundError as exc:
                raise MCPError(f"comando do servidor MCP nao encontrado: {self.command[0]!r}") from exc
            finally:
                if stderr_target is not subprocess.DEVNULL:
                    stderr_target.close()
            self._buf = b""
            self._chunks = queue.Queue()
            threading.Thread(target=self._pump_stdout, args=(self._proc.stdout, self._chunks),
                             name=f"mcp-{self.name}-stdout", daemon=True).start()
            self._tools = None
            # handshake MCP
            msg_id = self._next_id
            self._next_id += 1
            self._send({
                "jsonrpc": "2.0", "id": msg_id, "method": "initialize",
                "params": {
                    "protocolVersion": PROTOCOL_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "ableton-chat", "version": __version__},
                },
            })
            response = self._read_response(msg_id, 60)
            if "error" in response and response["error"]:
                raise MCPError(f"initialize falhou: {response['error']}")
            self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
            self._log(f"mcp '{self.name}' pronto: {' '.join(self.command)}")

    def list_tools(self, refresh: bool = False) -> list[dict]:
        with self._lock:
            if self._tools is None or refresh:
                result = self._request("tools/list", {}, timeout=60)
                self._tools = result.get("tools", [])
            return self._tools

    def call_tool(self, tool_name: str, arguments: dict | None = None, timeout: float = 120) -> str:
        with self._lock:
            result = self._request(
                "tools/call",
                {"name": tool_name, "arguments": arguments or {}},
                timeout=timeout,
            )
        content = result.get("content") or []
        parts = []
        for block in content:
            if isinstance(block, dict):
                parts.append(block.get("text") or json.dumps(block, ensure_ascii=False))
            else:
                parts.append(str(block))
        text = "\n".join(p for p in parts if p)
        if result.get("isError"):
            raise MCPError(text or f"ferramenta {tool_name} retornou erro")
        return text

    def close(self) -> None:
        with self._lock:
            proc, self._proc = self._proc, None
            if proc is None:
                return
            if proc.poll() is None:
                try:
                    proc.stdin.close()
                except Exception:
                    pass
                try:
                    proc.terminate()
                    proc.wait(timeout=3)
                except Exception:
                    try:
                        proc.kill()
                    except Exception:
                        pass
            for pipe in (proc.stdin, proc.stdout):
                try:
                    if pipe:
                        pipe.close()
                except Exception:
                    pass


_CLIENTS: dict[tuple, MCPClient] = {}
_CLIENTS_LOCK = threading.Lock()


def get_client(cfg: dict, log_path=None) -> MCPClient:
    """Cliente singleton para a configuracao MCP (reaproveita o processo uvx)."""
    spec = cfg["mcp"]
    key = (spec["command"], tuple(spec.get("args", [])))
    with _CLIENTS_LOCK:
        client = _CLIENTS.get(key)
        if client is None:
            client = MCPClient(
                spec["command"], spec.get("args", []), name=spec.get("name", "ableton"),
                log_path=log_path,
            )
            _CLIENTS[key] = client
        return client
