"""Claude Code adapter: ~/.claude/projects/<folder>/<session>.jsonl. Format notes: references/claude-code.md."""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path
from typing import Any

from .errors import TakeoutError
from .model import Event, Session, SessionRef
from .util import as_text, file_contains, home, mtime_iso, newest_first, prompt_title, read_jsonl, strip_injected, to_iso
from .agent_base import Adapter

class ClaudeCode(Adapter):
    agent = "claude-code"

    def __init__(self) -> None:
        self.root = Path(os.environ.get("CLAUDE_CONFIG_DIR") or home() / ".claude") / "projects"

    def available(self) -> bool:
        return self.root.is_dir()

    def _files(self) -> list[Path]:
        return newest_first(list(self.root.glob("*/*.jsonl"))) if self.available() else []

    def _path(self, session_id: str) -> Path:
        matches = list(self.root.glob(f"*/{session_id}.jsonl")) if self.available() else []
        if not matches:
            raise TakeoutError(f"No Claude Code session {session_id} under {self.root}")
        return newest_first(matches)[0]

    def _peek(self, path: Path) -> tuple[str, str]:
        title = cwd = first_prompt = ""
        side = path.with_suffix("") / "custom-title.json"
        if side.is_file():
            with contextlib.suppress(OSError, ValueError):
                title = json.loads(side.read_text(encoding="utf-8")).get("customTitle", "")
        for record in read_jsonl(path):
            kind = record.get("type")
            if kind == "custom-title" and record.get("customTitle"):
                title = record["customTitle"]
            elif kind == "summary" and record.get("summary") and not title:
                title = record["summary"]
            if not cwd and record.get("cwd"):
                cwd = record["cwd"]
            if not first_prompt and kind == "user" and not record.get("isMeta"):
                first_prompt = self._user_text(record.get("message", {}).get("content"))
        return title or prompt_title(first_prompt), cwd

    def list(self) -> list[SessionRef]:
        refs = []
        for path in self._files():
            title, cwd = self._peek(path)
            refs.append(SessionRef(self.agent, path.stem, title, cwd, mtime_iso(path), str(path)))
        return refs

    @staticmethod
    def _user_text(content: Any) -> str:
        if isinstance(content, str):
            return strip_injected(content)
        parts = []
        for block in content or []:
            if isinstance(block, dict) and block.get("type") == "text":
                parts.append(strip_injected(block.get("text", "")))
            elif isinstance(block, dict) and block.get("type") == "image":
                parts.append("[image]")
        return "\n\n".join(p for p in parts if p)

    @staticmethod
    def _result_text(content: Any) -> str:
        if isinstance(content, str):
            return content
        parts = []
        for block in content or []:
            if isinstance(block, dict):
                if block.get("type") == "text":
                    parts.append(block.get("text", ""))
                elif block.get("type") == "image":
                    parts.append("[image]")
                else:
                    parts.append(as_text(block))
        return "\n".join(parts)

    def load(self, session_id: str) -> Session:
        path = self._path(session_id)
        title, cwd = self._peek(path)
        sess = Session(self.agent, session_id, title=title, cwd=cwd, updated=mtime_iso(path))
        sess.raw_files.append(path)
        side_dir = path.with_suffix("")
        if side_dir.is_dir():
            sess.raw_dirs.append(side_dir)
            subagents = sorted(p.stem for p in (side_dir / "subagents").glob("*.jsonl"))
            if subagents:
                sess.extra["subagent_transcripts"] = subagents
        names: dict[str, str] = {}
        for record in read_jsonl(path):
            kind = record.get("type")
            if kind not in ("user", "assistant") or record.get("isSidechain"):
                continue
            ts = to_iso(record.get("timestamp"))
            if ts and not sess.created:
                sess.created = ts
            message = record.get("message") or {}
            content = message.get("content")
            if kind == "assistant":
                if message.get("model") and not message["model"].startswith("<"):
                    sess.extra.setdefault("models", [])
                    if message["model"] not in sess.extra["models"]:
                        sess.extra["models"].append(message["model"])
                if record.get("gitBranch"):
                    sess.extra["git_branch"] = record["gitBranch"]
                if record.get("version"):
                    sess.extra["agent_version"] = record["version"]
                if record.get("isApiErrorMessage"):
                    sess.events.append(Event("error", self._result_text(content), ts=ts))
                    continue
                for block in content if isinstance(content, list) else [{"type": "text", "text": content}]:
                    btype = block.get("type")
                    if btype == "text" and block.get("text", "").strip():
                        sess.events.append(Event("assistant", block["text"], ts=ts))
                    elif btype == "thinking" and block.get("thinking", "").strip():
                        sess.events.append(Event("thinking", block["thinking"], ts=ts))
                    elif btype in ("tool_use", "server_tool_use"):
                        names[block.get("id", "")] = block.get("name", "")
                        sess.events.append(
                            Event("tool_call", as_text(block.get("input")), block.get("name", ""), ts, block.get("id", ""))
                        )
                    elif btype and btype.endswith("_tool_result"):
                        sess.events.append(Event("tool_result", as_text(block.get("content")), btype, ts))
                continue
            # user record
            if record.get("isMeta"):
                continue
            if record.get("isCompactSummary"):
                sess.events.append(Event("compaction", self._user_text(content), ts=ts))
                continue
            if isinstance(content, list):
                for block in content:
                    if isinstance(block, dict) and block.get("type") == "tool_result":
                        call_id = block.get("tool_use_id", "")
                        sess.events.append(
                            Event(
                                "tool_result",
                                self._result_text(block.get("content")),
                                names.get(call_id, ""),
                                ts,
                                call_id,
                                bool(block.get("is_error")),
                            )
                        )
            text = self._user_text(content)
            if text:
                sess.events.append(Event("user", text, ts=ts))
        return sess

    def find_marker(self, token: str) -> str | None:
        needle = token.encode()
        for path in self._files()[:40]:
            if file_contains(path, needle):
                return path.stem
        return None
