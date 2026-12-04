"""The `Adapter` interface each agent module implements."""

from __future__ import annotations

import os
from pathlib import Path

from .errors import TakeoutError
from .model import Session, SessionRef

class Adapter:
    agent = ""

    def available(self) -> bool:
        raise NotImplementedError

    def list(self) -> list[SessionRef]:
        raise NotImplementedError

    def load(self, session_id: str) -> Session:
        raise NotImplementedError

    def find_marker(self, token: str) -> str | None:
        raise NotImplementedError

    def newest_for_cwd(self, cwd: str) -> str | None:
        for ref in self.list():
            if ref.cwd and os.path.realpath(ref.cwd) == os.path.realpath(cwd):
                return ref.id
        return None

    def resolve_env_id(self, value: str) -> str:
        return value

    def session_file(self, session_id: str) -> Path | None:
        """The file this chat is appended to, if it has its own (used to break detection ties)."""
        finder = getattr(self, "_path", None)
        if finder is None:
            return None
        try:
            return finder(session_id)
        except TakeoutError:
            return None
