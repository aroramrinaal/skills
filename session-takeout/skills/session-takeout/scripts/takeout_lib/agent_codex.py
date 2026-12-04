"""Codex adapter: ~/.codex/sessions rollout JSONL (plus zstd archives). Format notes: references/codex.md."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from .errors import TakeoutError
from .model import Event, Session, SessionRef
from .util import as_text, file_contains, home, mtime_iso, newest_first, pretty_json_string, prompt_title, read_jsonl, to_iso
from .agent_base import Adapter

CODEX_INJECTED_RE = re.compile(r"^\s*<([a-zA-Z_][\w\-]*)[^>]*>[\s\S]*</\1>\s*$")
CODEX_INJECTED_PREFIXES = ("# AGENTS.md instructions", "<environment_context>", "<user_instructions>")
UUID_RE = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
LEGACY_CODEX_ITEMS = {
    "message", "reasoning", "function_call", "function_call_output", "custom_tool_call",
    "custom_tool_call_output", "local_shell_call", "web_search_call",
}


class Codex(Adapter):
    agent = "codex"

    def __init__(self) -> None:
        self.root = Path(os.environ.get("CODEX_HOME") or home() / ".codex")

    def available(self) -> bool:
        return (self.root / "sessions").is_dir() or (self.root / "archived_sessions").is_dir()

    def _files(self, include_archived: bool = True) -> list[Path]:
        files = list((self.root / "sessions").glob("**/rollout-*.jsonl"))
        if include_archived:
            files += list((self.root / "archived_sessions").glob("rollout-*.jsonl*"))
        return newest_first(files)

    @staticmethod
    def _id_from_name(path: Path) -> str:
        match = re.search(rf"rollout-[\dT\-]+?-({UUID_RE})", path.name)
        return match.group(1) if match else path.stem

    def _titles(self) -> dict[str, str]:
        titles: dict[str, str] = {}
        index = self.root / "session_index.jsonl"
        if index.is_file():
            for record in read_jsonl(index):
                if record.get("id") and record.get("thread_name"):
                    titles[record["id"]] = record["thread_name"]
        return titles

    def _path(self, session_id: str) -> Path:
        candidates = [p for p in self._files() if session_id in p.name]
        if not candidates:
            raise TakeoutError(f"No Codex rollout for thread {session_id} under {self.root}")
        exact = [p for p in candidates if self._id_from_name(p) == session_id]
        return (exact or candidates)[0]

    @staticmethod
    def _message_text(content: Any) -> str:
        parts = []
        for block in content or []:
            if not isinstance(block, dict):
                continue
            if block.get("type") in ("input_text", "output_text", "text"):
                parts.append(block.get("text", ""))
            elif block.get("type") in ("input_image", "image"):
                parts.append("[image]")
        return "\n".join(p for p in parts if p).strip()

    @staticmethod
    def _injected(text: str) -> bool:
        return text.startswith(CODEX_INJECTED_PREFIXES) or bool(CODEX_INJECTED_RE.match(text))

    @staticmethod
    def _normalize(record: dict) -> tuple[str, dict]:
        """(kind, payload). Rollouts before ~Oct 2025 have a bare header line and bare items."""
        if "payload" in record:
            return record.get("type") or "", record.get("payload") or {}
        if record.get("type") in LEGACY_CODEX_ITEMS:
            return "response_item", record
        if "type" not in record and record.get("id") and record.get("timestamp"):
            return "legacy_meta", record
        return record.get("type") or record.get("record_type") or "", {}

    def _meta(self, path: Path) -> tuple[str, str]:
        cwd = first_prompt = ""
        for record in read_jsonl(path):
            kind, payload = self._normalize(record)
            if kind == "session_meta":
                cwd = payload.get("cwd", "")
            if kind == "response_item" and payload.get("type") == "message" and payload.get("role") == "user":
                text = self._message_text(payload.get("content"))
                if text and self._injected(text):
                    found = re.search(r"<cwd>(.*?)</cwd>", text)
                    cwd = cwd or (found.group(1).strip() if found else "")
                elif text:
                    first_prompt = text
                    break
        return cwd, first_prompt

    def list(self) -> list[SessionRef]:
        titles = self._titles()
        refs, seen = [], set()
        for path in self._files():
            sid = self._id_from_name(path)
            if sid in seen:
                continue
            seen.add(sid)
            cwd, prompt = self._meta(path) if path.suffix != ".zst" else ("", "")
            refs.append(SessionRef(self.agent, sid, titles.get(sid) or prompt_title(prompt), cwd, mtime_iso(path), str(path)))
        return refs

    @staticmethod
    def _tool_output(output: Any) -> str:
        if isinstance(output, str):
            try:
                parsed = json.loads(output)
            except ValueError:
                return output
            if isinstance(parsed, dict) and "output" in parsed:
                return as_text(parsed["output"])
            return as_text(parsed)
        if isinstance(output, dict):
            return as_text(output.get("content") or output.get("output") or output)
        if isinstance(output, list):
            return Codex._message_text(output) or as_text(output)
        return as_text(output)

    def load(self, session_id: str) -> Session:
        path = self._path(session_id)
        sess = Session(self.agent, session_id, title=self._titles().get(session_id, ""), updated=mtime_iso(path))
        sess.raw_files.append(path)
        names: dict[str, str] = {}
        for record in read_jsonl(path):
            ts = to_iso(record.get("timestamp"))
            kind, payload = self._normalize(record)
            if kind == "legacy_meta":
                sess.created = ts
                git = record.get("git") or {}
                if git.get("branch"):
                    sess.extra["git_branch"] = git["branch"]
                continue
            if kind == "session_meta":
                sess.cwd = payload.get("cwd", "")
                sess.created = to_iso(payload.get("timestamp")) or ts
                git = payload.get("git") or {}
                if git.get("branch"):
                    sess.extra["git_branch"] = git["branch"]
                for key in ("cli_version", "originator", "model_provider"):
                    if payload.get(key):
                        sess.extra[key] = payload[key]
                continue
            if kind == "turn_context" and payload.get("model"):
                sess.extra.setdefault("models", [])
                if payload["model"] not in sess.extra["models"]:
                    sess.extra["models"].append(payload["model"])
                continue
            if kind == "compacted":
                sess.events.append(Event("compaction", as_text(payload.get("message")), ts=ts))
                continue
            if kind != "response_item":
                continue
            ptype = payload.get("type")
            if ptype == "message":
                role = payload.get("role")
                text = self._message_text(payload.get("content"))
                if not text:
                    continue
                if role == "user" and not self._injected(text):
                    sess.events.append(Event("user", text, ts=ts))
                elif role == "user" and not sess.cwd:
                    found = re.search(r"<cwd>(.*?)</cwd>", text)  # legacy rollouts carry cwd only here
                    sess.cwd = found.group(1).strip() if found else ""
                elif role == "assistant":
                    sess.events.append(Event("assistant", text, ts=ts))
            elif ptype == "reasoning":
                summary = "\n\n".join(
                    s.get("text", "") for s in payload.get("summary") or [] if isinstance(s, dict)
                ).strip()
                if not summary:
                    summary = "\n\n".join(
                        c.get("text", "") for c in payload.get("content") or [] if isinstance(c, dict)
                    ).strip()
                if summary:
                    sess.events.append(Event("thinking", summary, ts=ts))
            elif ptype in ("function_call", "custom_tool_call"):
                call_id = payload.get("call_id", "")
                names[call_id] = payload.get("name", "")
                args = payload.get("arguments") if ptype == "function_call" else payload.get("input")
                sess.events.append(Event("tool_call", pretty_json_string(args), payload.get("name", ""), ts, call_id))
            elif ptype in ("function_call_output", "custom_tool_call_output"):
                call_id = payload.get("call_id", "")
                sess.events.append(
                    Event("tool_result", self._tool_output(payload.get("output")), names.get(call_id, ""), ts, call_id)
                )
            elif ptype == "local_shell_call":
                action = payload.get("action") or {}
                command = action.get("command")
                text = " ".join(command) if isinstance(command, list) else as_text(action)
                sess.events.append(Event("tool_call", text, "shell", ts, payload.get("call_id", "")))
            elif ptype == "web_search_call":
                sess.events.append(Event("tool_call", as_text(payload.get("action")), "web_search", ts))
            elif ptype == "agent_message":  # multi-agent: a task or reply from another agent thread
                text = self._message_text(payload.get("content"))
                who = f"{payload.get('author', 'agent')} → {payload.get('recipient', '')}".strip(" →")
                if text:
                    sess.events.append(Event("system", f"Message from {who}:\n{text}", ts=ts))
        if not sess.title:
            first = next((e.text for e in sess.events if e.kind == "user"), "")
            sess.title = prompt_title(first)
        return sess

    def find_marker(self, token: str) -> str | None:
        needle = token.encode()
        for path in self._files(include_archived=False)[:40]:
            if file_contains(path, needle):
                return self._id_from_name(path)
        return None
