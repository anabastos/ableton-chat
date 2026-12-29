"""Cerebros do chat: Claude Code CLI, Hermes (API do NAS) e Anthropic API direta.

Todos expoem stream(session, message) -> iterador de eventos:
  {"type": "text", "delta": "..."}            texto novo do modelo
  {"type": "tool_call", "name", "input"}      chamou uma ferramenta do Live
  {"type": "tool_result", "name", "preview"}  resultado (resumido) da ferramenta
  {"type": "session", "session_id"}           sessao logada no cerebro
  {"type": "done", "text": "..."}             fim da resposta
  {"type": "error", "message": "..."}         falha
"""
from __future__ import annotations

import json
import re
import subprocess
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Iterator

from .config import APP_DIR, HERMES_CORE_TOOLS, resolve_bin, secret
from .mcp import NO_WINDOW, MCPClient, MCPError, get_client

SYSTEM_CLAUDE = (
    "Voce e o assistente de producao musical da Ana dentro do Ableton Live 12 (Windows). "
    "Interaja com o Live pelas ferramentas MCP do servidor 'ableton' (nomes mcp__ableton__*). "
    "Antes de mudar algo, olhe o estado com get_session_snapshot. "
    "Se uma ferramenta falhar, leia o erro e tente outra abordagem; nao invente parametros. "
    "Responda em portugues do Brasil, curto e direto, dizendo o que mudou."
)

SYSTEM_ANTHROPIC = (
    "Voce e o assistente de producao musical da Ana dentro do Ableton Live 12. "
    "Use as ferramentas fornecidas para ler e mudar o Live. Antes de mudar algo, olhe o "
    "estado com get_session_snapshot. Se uma ferramenta falhar, leia o erro e tente outra "
    "abordagem; nao invente parametros. Responda em portugues do Brasil, curto e direto."
)

SYSTEM_HERMES = """Voce e o assistente de producao musical da Ana dentro do Ableton Live 12, falando pela janela de chat do ableton-chat.

Voce tem acesso a API do Live por ferramentas. Elas NAO aparecem como function calling: voce pede a execucao escrevendo um bloco no formato exato:

```ableton_calls
[{{"tool": "nome_da_ferramenta", "args": {{...}}}}]
```

Regras:
- Para agir no Live, responda SOMENTE com esse bloco (pode ter varias chamadas na lista).
- Depois de cada bloco voce recebe "Resultados: [...]" com a resposta de cada ferramenta; ai continue (outro bloco ou a resposta final).
- Quando terminar, responda em portugues do Brasil, curto e direto, sem bloco.
- Antes de mudar algo, veja o estado com get_session_snapshot. Se uma ferramenta der erro, leia e tente outra abordagem; nao invente parametros.
- Nao use ferramentas proprias suas (terminal, arquivos, web) para mexer no Live: use o bloco acima.

Ferramentas disponiveis:
{TOOLS}
"""


def _clip(text: str, limit: int) -> str:
    text = text or ""
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [{len(text) - limit} chars cortados]"


class Brain:
    name = ""

    def stream(self, session: dict, message: str) -> Iterator[dict]:  # pragma: no cover
        raise NotImplementedError


# --------------------------------------------------------------------- Claude Code CLI
class ClaudeCodeBrain(Brain):
    """Cada mensagem vira um `claude -p` que continua a mesma sessao via --resume.

    As ferramentas do Live vem do servidor MCP configurado em ~/.ableton-chat/mcp.json.
    """

    name = "claude"

    def __init__(self, cfg: dict, app_dir: Path | None = None):
        self.cfg = cfg["claude"]
        self.mcp_spec = cfg["mcp"]
        self.app_dir = Path(app_dir or APP_DIR)

    def mcp_config_path(self) -> Path:
        spec = self.mcp_spec
        data = {"mcpServers": {spec["name"]: {"command": resolve_bin(spec["command"]),
                                              "args": spec.get("args", [])}}}
        path = self.app_dir / "mcp.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return path

    def build_command(self, message: str, session_id: str | None = None) -> list[str]:
        # A mensagem vai pelo stdin, nao pela linha de comando: no Windows o
        # `claude.cmd` do npm passa pelo cmd.exe, que quebra acentos e
        # caracteres como & | % < > em argumentos.
        cmd = [
            resolve_bin(self.cfg.get("bin") or "claude"),
            "-p",
            "--output-format", "stream-json",
            "--verbose",
            "--mcp-config", str(self.mcp_config_path()),
            "--append-system-prompt", SYSTEM_CLAUDE,
        ]
        for tool in self.cfg.get("allowed_tools") or []:
            cmd += ["--allowedTools", tool]
        if self.cfg.get("model"):
            cmd += ["--model", self.cfg["model"]]
        if session_id:
            cmd += ["--resume", session_id]
        cmd += list(self.cfg.get("extra_args") or [])
        return cmd

    def stream(self, session: dict, message: str) -> Iterator[dict]:
        session_id = session.get("claude_session_id")
        timeout_s = float(self.cfg.get("timeout_s") or 900)
        for attempt in (1, 2):
            cmd = self.build_command(message, session_id)
            try:
                proc = subprocess.Popen(
                    cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding="utf-8", errors="replace", bufsize=1,
                    cwd=str(self.app_dir), creationflags=NO_WINDOW,
                )
            except FileNotFoundError:
                yield {"type": "error", "message": f"CLI do Claude Code nao encontrado ({cmd[0]!r}). "
                                                   "Instale o Claude Code ou use o modo Hermes."}
                return

            try:
                proc.stdin.write(message)
                proc.stdin.close()
            except OSError:
                pass

            stderr_lines: list[str] = []
            stderr_thread = threading.Thread(
                target=lambda: stderr_lines.extend(proc.stderr.read().splitlines()), daemon=True)
            stderr_thread.start()
            timer = threading.Timer(timeout_s, proc.kill)
            timer.start()

            texts: list[str] = []
            tool_names: dict[str, str] = {}
            got_result = False
            try:
                for raw in proc.stdout:
                    raw = raw.strip()
                    if not raw:
                        continue
                    try:
                        ev = json.loads(raw)
                    except ValueError:
                        continue
                    etype = ev.get("type")
                    if etype == "system" and ev.get("subtype") == "init":
                        sid = ev.get("session_id")
                        if sid:
                            session_id = sid
                            yield {"type": "session", "brain": "claude", "session_id": sid}
                    elif etype == "assistant":
                        for block in ((ev.get("message") or {}).get("content") or []):
                            if not isinstance(block, dict):
                                continue
                            if block.get("type") == "text" and block.get("text", "").strip():
                                texts.append(block["text"])
                                yield {"type": "text", "delta": block["text"]}
                            elif block.get("type") == "tool_use":
                                tool_names[block.get("id", "")] = block.get("name", "")
                                yield {"type": "tool_call", "name": block.get("name", ""),
                                       "input": block.get("input") or {}}
                    elif etype == "user":
                        for block in ((ev.get("message") or {}).get("content") or []):
                            if isinstance(block, dict) and block.get("type") == "tool_result":
                                content = block.get("content")
                                if isinstance(content, list):
                                    content = "\n".join(
                                        (b.get("text") or "") for b in content if isinstance(b, dict))
                                yield {"type": "tool_result",
                                       "name": tool_names.get(block.get("tool_use_id", ""), ""),
                                       "preview": _clip(str(content or ""), 300)}
                    elif etype == "result":
                        got_result = True
                        final = ev.get("result") or "".join(texts)
                        sid = ev.get("session_id") or session_id
                        if sid:
                            session_id = sid
                        is_error = bool(ev.get("is_error"))
                        yield {"type": "done", "text": final, "session_id": session_id,
                               "is_error": is_error}
                        break
            finally:
                timer.cancel()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    proc.kill()
                stderr_thread.join(timeout=1)
                for pipe in (proc.stdout, proc.stderr):
                    try:
                        if pipe:
                            pipe.close()
                    except Exception:
                        pass

            if session_id:
                session["claude_session_id"] = session_id

            if got_result:
                return

            stderr_text = "\n".join(stderr_lines)
            if attempt == 1 and session_id and "No conversation found" in stderr_text:
                # sessao antiga sumiu (outra maquina/pasta): recomeca sem --resume
                session_id = None
                session.pop("claude_session_id", None)
                continue
            tail = _clip(stderr_text.strip() or "(sem stderr)", 600)
            yield {"type": "error", "message": f"Claude Code saiu sem resultado (exit {proc.returncode}):\n{tail}"}
            return


# --------------------------------------------------------------------- Hermes (tool use por texto)
_CALL_BLOCK_RE = re.compile(r"```[A-Za-z_]*\s*(.*?)```", re.S)


def parse_hermes_calls(text: str) -> list[dict] | None:
    """Extrai [{'tool': ..., 'args': {...}}] de um bloco ```ableton_calls```."""
    if not text:
        return None
    candidates = _CALL_BLOCK_RE.findall(text) or [text]
    for candidate in candidates:
        start, end = candidate.find("["), candidate.rfind("]")
        if start == -1 or end <= start:
            continue
        try:
            data = json.loads(candidate[start:end + 1])
        except ValueError:
            continue
        if not isinstance(data, list) or not data:
            continue
        calls = []
        for item in data:
            if not isinstance(item, dict):
                calls = []
                break
            name = item.get("tool") or item.get("name")
            if not isinstance(name, str):
                calls = []
                break
            args = item.get("args", item.get("arguments", item.get("input", {})))
            calls.append({"tool": name, "args": args if isinstance(args, dict) else {}})
        if calls:
            return calls
    return None


class HermesBrain(Brain):
    """Conversa com o Hermes (api_server compativel com OpenAI) e executa as
    ferramentas do Live que ele pedir num bloco ```ableton_calls```."""

    name = "hermes"

    def __init__(self, cfg: dict, app_dir: Path | None = None, client: MCPClient | None = None):
        self.cfg = cfg["hermes"]
        self.full_cfg = cfg
        self.app_dir = Path(app_dir or APP_DIR)
        self._client = client

    def _mcp(self) -> MCPClient:
        return self._client or get_client(self.full_cfg, log_path=str(self.app_dir / "logs" / "mcp.log"))

    def tool_catalog(self) -> str:
        tools = self._mcp().list_tools()
        wanted = self.cfg.get("tools", "core")
        if wanted == "all":
            chosen = tools
        elif isinstance(wanted, list):
            chosen = [t for t in tools if t["name"] in set(wanted)]
        else:
            chosen = [t for t in tools if t["name"] in set(HERMES_CORE_TOOLS)]
        lines = []
        for tool in chosen:
            schema = tool.get("inputSchema") or {}
            props = schema.get("properties") or {}
            required = set(schema.get("required") or [])
            args = ", ".join(
                f"{p}{'' if p in required else '?'}:{(spec or {}).get('type', 'any')}"
                for p, spec in props.items()
            )
            desc = ((tool.get("description") or "").strip().splitlines() or [""])[0][:170]
            lines.append(f"- {tool['name']}({args}) - {desc}")
        return "\n".join(lines)

    def _complete(self, messages: list[dict]) -> str:
        base_url = (self.cfg.get("base_url") or "").rstrip("/")
        if not base_url:
            raise RuntimeError("hermes.base_url nao configurado")
        body = {
            "model": self.cfg.get("model") or "hermes",
            "messages": messages,
            "stream": False,
        }
        headers = {"Content-Type": "application/json"}
        key = secret("HERMES_API_KEY", "hermes.api_key", self.full_cfg)
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(
            base_url + "/v1/chat/completions",
            data=json.dumps(body).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=float(self.cfg.get("timeout_s") or 240)) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:400]
            raise RuntimeError(f"Hermes HTTP {exc.code}: {detail}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Hermes inacessivel em {base_url}: {exc.reason}") from None
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"Hermes respondeu sem choices: {str(data)[:300]}")
        return ((choices[0].get("message") or {}).get("content") or "").strip()

    def stream(self, session: dict, message: str) -> Iterator[dict]:
        client = self._mcp()
        try:
            catalog = self.tool_catalog()
        except MCPError as exc:
            yield {"type": "error", "message": f"ponte com o Live indisponivel: {exc}"}
            return

        system = SYSTEM_HERMES.replace("{TOOLS}", catalog)
        messages: list[dict] = [{"role": "system", "content": system}]
        history = list(session.get("messages") or [])
        # o store ja gravou a mensagem atual como ultima "user"; nao repetir
        if history and history[-1].get("role") == "user" and history[-1].get("text") == message:
            history = history[:-1]
        for item in history[-8:]:
            if item.get("role") in ("user", "assistant"):
                messages.append({"role": item["role"], "content": item.get("text", "")})
        messages.append({"role": "user", "content": message})

        max_rounds = int(self.cfg.get("max_tool_rounds") or 5)
        for _ in range(max_rounds):
            try:
                content = self._complete(messages)
            except Exception as exc:  # rede, HTTP, parse
                yield {"type": "error", "message": str(exc)}
                return
            calls = parse_hermes_calls(content)
            if not calls:
                yield {"type": "text", "delta": content}
                yield {"type": "done", "text": content}
                return

            results = []
            for call in calls:
                yield {"type": "tool_call", "name": call["tool"], "input": call["args"]}
                try:
                    out = client.call_tool(call["tool"], call["args"])
                except MCPError as exc:
                    out = f"ERRO: {exc}"
                yield {"type": "tool_result", "name": call["tool"], "preview": _clip(out, 300)}
                results.append({"tool": call["tool"], "result": _clip(out, 3500)})
            messages.append({"role": "assistant", "content": content})
            messages.append({"role": "user",
                             "content": "Resultados:\n" + json.dumps(results, ensure_ascii=False)})

        yield {"type": "error",
               "message": f"limite de {max_rounds} rodadas de ferramentas no modo Hermes"}


# --------------------------------------------------------------------- Anthropic API nativa
class AnthropicBrain(Brain):
    """Loop de tool use direto na API da Anthropic (precisa de ANTHROPIC_API_KEY)."""

    name = "anthropic"

    def __init__(self, cfg: dict, app_dir: Path | None = None, client: MCPClient | None = None):
        self.cfg = cfg["anthropic"]
        self.full_cfg = cfg
        self.app_dir = Path(app_dir or APP_DIR)
        self._client = client

    def _mcp(self) -> MCPClient:
        return self._client or get_client(self.full_cfg, log_path=str(self.app_dir / "logs" / "mcp.log"))

    def _post(self, body: dict) -> dict:
        key = secret("ANTHROPIC_API_KEY", "anthropic.api_key", self.full_cfg)
        if not key:
            raise RuntimeError("ANTHROPIC_API_KEY nao configurada (coloque em ~/.ableton-chat/.env)")
        req = urllib.request.Request(
            (self.cfg.get("base_url") or "https://api.anthropic.com").rstrip("/") + "/v1/messages",
            data=json.dumps(body).encode("utf-8"),
            headers={
                "x-api-key": key,
                "anthropic-version": "2023-06-01",
                "content-type": "application/json",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=float(self.cfg.get("timeout_s") or 180)) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:600]
            raise RuntimeError(f"Anthropic HTTP {exc.code}: {detail}") from None
        except urllib.error.URLError as exc:
            raise RuntimeError(f"Anthropic inacessivel: {exc.reason}") from None

    def stream(self, session: dict, message: str) -> Iterator[dict]:
        client = self._mcp()
        try:
            tools = [
                {
                    "name": t["name"],
                    "description": (t.get("description") or "")[:1024],
                    "input_schema": t.get("inputSchema") or {"type": "object", "properties": {}},
                }
                for t in client.list_tools()
            ]
        except MCPError as exc:
            yield {"type": "error", "message": f"ponte com o Live indisponivel: {exc}"}
            return

        history: list = session.setdefault("anthropic_messages", [])
        history.append({"role": "user", "content": message})
        collected: list[str] = []
        max_rounds = int(self.cfg.get("max_tool_rounds") or 12)

        for _ in range(max_rounds):
            body = {
                "model": self.cfg.get("model") or "claude-sonnet-5",
                "max_tokens": int(self.cfg.get("max_tokens") or 8000),
                "system": SYSTEM_ANTHROPIC,
                "tools": tools,
                "messages": history,
            }
            try:
                data = self._post(body)
            except Exception as exc:
                yield {"type": "error", "message": str(exc)}
                return
            blocks = data.get("content") or []
            history.append({"role": "assistant", "content": blocks})
            texts = [b.get("text", "") for b in blocks if b.get("type") == "text" and b.get("text")]
            if texts:
                collected.append("\n".join(texts))
                yield {"type": "text", "delta": "\n".join(texts)}
            tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
            if not tool_uses:
                yield {"type": "done", "text": "\n".join(collected)}
                return
            results = []
            for tu in tool_uses:
                yield {"type": "tool_call", "name": tu.get("name", ""), "input": tu.get("input") or {}}
                try:
                    out = client.call_tool(tu["name"], tu.get("input") or {})
                except MCPError as exc:
                    out = f"ERRO: {exc}"
                yield {"type": "tool_result", "name": tu.get("name", ""), "preview": _clip(out, 300)}
                results.append({"type": "tool_result", "tool_use_id": tu.get("id", ""),
                                "content": _clip(out, 18000)})
            history.append({"role": "user", "content": results})

        yield {"type": "error", "message": f"limite de {max_rounds} rodadas de ferramentas"}


def make_brain(name: str | None, cfg: dict, app_dir: Path | None = None) -> Brain:
    key = (name or cfg.get("default_brain") or "claude").lower()
    if key == "claude":
        return ClaudeCodeBrain(cfg, app_dir)
    if key == "hermes":
        return HermesBrain(cfg, app_dir)
    if key == "anthropic":
        return AnthropicBrain(cfg, app_dir)
    raise ValueError(f"cerebro desconhecido: {name!r}")
