"""Persistencia simples do historico de conversas (um JSON em ~/.ableton-chat)."""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

MAX_MESSAGES = 400


class SessionStore:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._lock = threading.RLock()
        self._data: dict = self._load()

    def _load(self) -> dict:
        if not self.path.exists():
            return {"sessions": {}}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"sessions": {}}

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        try:
            tmp.write_text(json.dumps(self._data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.path)
        except OSError:
            pass

    def get(self, session_id: str) -> dict:
        with self._lock:
            session = self._data["sessions"].setdefault(session_id, {"messages": []})
            session.setdefault("messages", [])
            return session

    def append(self, session_id: str, role: str, text: str) -> None:
        with self._lock:
            session = self.get(session_id)
            session["messages"].append({"role": role, "text": text, "ts": int(time.time())})
            del session["messages"][:-MAX_MESSAGES]
            self._save()

    def reset(self, session_id: str) -> None:
        with self._lock:
            self._data["sessions"][session_id] = {"messages": []}
            self._save()

    def update_state(self, session_id: str, **fields) -> None:
        with self._lock:
            session = self.get(session_id)
            session.update(fields)
            self._save()
