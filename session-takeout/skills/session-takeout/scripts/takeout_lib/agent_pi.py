"""Pi adapter: per-session JSONL trees. Format notes: references/pi.md."""

from __future__ import annotations

import contextlib
import json
import os
import re
from pathlib import Path
from typing import Any

from .errors import TakeoutError
from .model import Event, Session, SessionRef
from .util import as_text, file_contains, home, mtime_iso, newest_first, prompt_title, read_jsonl, to_iso
from .agent_base import Adapter

class Pi(Adapter):
    agent = "pi"

    def __init__(self) -> None:
        agent_dir = Path(os.environ.get("PI_CODING_AGENT_DIR") or home() / ".pi" / "agent")
        self.root = Path(os.environ.get("PI_CODING_AGENT_SESSION_DIR") or agent_dir / "sessions")

    def available(self) -> bool:
        return self.root.is_dir()

    def _files(self) -> list[Path]:
        return newest_first(list(self.root.glob("*/*.jsonl"))) if self.available() else []

    @staticmethod
    def _header(path: Path) -> dict:
        with contextlib.suppress(OSError, ValueError):
            with path.open("r", encoding="utf-8", errors="replace") as fh:
                record = json.loads(fh.readline())
                if isinstance(record, dict) and record.get("type") == "session":
                    return record
        return {}

    def _path(self, session_id: str) -> Path:
        candidate = Path(session_id)
        if candidate.suffix == ".jsonl" and candidate.is_file():
            return candidate
        for path in self._files():
            if path.stem.endswith(session_id) or self._header(path).get("id") == session_id:
                return path
        raise TakeoutError(f"No Pi session {session_id} under {self.root}")

    def resolve_env_id(self, value: str) -> str:
        return value  # PI_SESSION_FILE is a path; _path accepts both

    def list(self) -> list[SessionRef]:
        refs = []
        for path in self._files():
            header = self._header(path)
            title, first = "", ""
            for record in read_jsonl(path):
                if record.get("type") == "session_info" and record.get("name"):
                    title = record["name"]
                if not first and record.get("type") == "message":
                    msg = record.get("message") or {}
                    if msg.get("role") == "user":
                        first = self._content_text(msg.get("content"))
            refs.append(
                SessionRef(self.agent, header.get("id") or path.stem, title or prompt_title(first), header.get("cwd", ""), mtime_iso(path), str(path))
            )
        return refs

    @staticmethod
    def _content_text(content: Any) -> str:
        if isinstance(content, str):
            return content.strip()
        parts = []
        for block in content or []:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif block.get("type") == "image":
                    parts.append("[image]")
        return "\n".join(p for p in parts if p).strip()

    def load(self, session_id: str) -> Session:
        path = self._path(session_id)
        records = list(read_jsonl(path))
        header = records[0] if records and records[0].get("type") == "session" else {}
        sess = Session(
            self.agent,
            header.get("id") or path.stem,
            cwd=header.get("cwd", ""),
            created=to_iso(header.get("timestamp")),
            updated=mtime_iso(path),
        )
        sess.raw_files.append(path)
        entries = [r for r in records if r.get("type") != "session" and r.get("id")]
        by_id = {e["id"]: e for e in entries}
        branch: list[dict] = []
        leaf = entries[-1] if entries else None
        seen: set[str] = set()
        while leaf is not None and leaf["id"] not in seen:
            seen.add(leaf["id"])
            branch.append(leaf)
            leaf = by_id.get(leaf.get("parentId") or "")
        branch.reverse()
        if len(branch) < len(entries):
            sess.extra["entries_on_other_branches"] = len(entries) - len(branch)
        for entry in records:
            if entry.get("type") == "session_info" and entry.get("name"):
                sess.title = entry["name"]
        names: dict[str, str] = {}
        for entry in branch:
            ts = to_iso(entry.get("timestamp"))
            etype = entry.get("type")
            if etype == "message":
                self._message_events(sess, entry.get("message") or {}, ts, names)
            elif etype in ("compaction", "branch_summary"):
                sess.events.append(Event("compaction", entry.get("summary", ""), ts=ts))
            elif etype == "custom_message" and entry.get("display"):
                sess.events.append(Event("system", self._content_text(entry.get("content")), ts=ts))
            elif etype == "model_change":
                model = f"{entry.get('provider', '')}/{entry.get('modelId', '')}".strip("/")
                sess.extra.setdefault("models", [])
                if model and model not in sess.extra["models"]:
                    sess.extra["models"].append(model)
        if not sess.title:
            sess.title = prompt_title(next((e.text for e in sess.events if e.kind == "user"), ""))
        return sess

    def _message_events(self, sess: Session, msg: dict, ts: str, names: dict[str, str]) -> None:
        role = msg.get("role")
        if role == "user":
            text = self._content_text(msg.get("content"))
            if text:
                sess.events.append(Event("user", text, ts=ts))
        elif role == "assistant":
            for block in msg.get("content") or []:
                btype = block.get("type")
                if btype == "text" and block.get("text", "").strip():
                    sess.events.append(Event("assistant", block["text"], ts=ts))
                elif btype == "thinking" and block.get("thinking", "").strip() and not block.get("redacted"):
                    sess.events.append(Event("thinking", block["thinking"], ts=ts))
                elif btype == "toolCall":
                    names[block.get("id", "")] = block.get("name", "")
                    sess.events.append(Event("tool_call", as_text(block.get("arguments")), block.get("name", ""), ts, block.get("id", "")))
            if msg.get("errorMessage"):
                sess.events.append(Event("error", msg["errorMessage"], ts=ts))
        elif role == "toolResult":
            call_id = msg.get("toolCallId", "")
            sess.events.append(
                Event(
                    "tool_result",
                    self._content_text(msg.get("content")),
                    msg.get("toolName") or names.get(call_id, ""),
                    ts,
                    call_id,
                    bool(msg.get("isError")),
                )
            )
        else:
            text = self._content_text(msg.get("content")) or as_text(msg.get("output") or msg.get("command"))
            if text:
                sess.events.append(Event("system", f"{role}: {text}", ts=ts))

    def find_marker(self, token: str) -> str | None:
        needle = token.encode()
        for path in self._files()[:40]:
            if file_contains(path, needle):
                return str(path)
        return None

    def newest_for_cwd(self, cwd: str) -> str | None:
        # Pi uses path.resolve() (symlinks kept), so try that first, then the realpath.
        for resolved in dict.fromkeys((os.path.abspath(cwd), os.path.realpath(cwd))):
            safe = "--" + re.sub(r"[/\\:]", "-", re.sub(r"^[/\\]", "", resolved)) + "--"
            files = newest_first(list((self.root / safe).glob("*.jsonl")))
            if files:
                return str(files[0])
        return None
