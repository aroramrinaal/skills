#!/usr/bin/env python3
"""session-takeout: export a coding-agent chat to readable Markdown plus a raw copy.

Supports Claude Code, Codex, OpenCode, Antigravity, Pi, and mca. Standard library only
(Python 3.10+). Reads agent storage read-only: SQLite stores are snapshotted into a
temp directory (database + WAL + SHM) before they are opened.

Subcommands:
  detect   Which agent is running and which chat is the current one (JSON).
  list     Recent chats for one or all agents.
  marker   Print a fresh random marker for the marker fallback.
  export   Write conversation-only.md, transcript-with-tool-logs.md, metadata.json, raw/,
           and print the facts SUMMARY.md needs (`for_summary`).
  summary  Write SUMMARY.md into an export folder from stdin, with the same redaction.

Exit codes: 0 success, 2 a clear error (message on stderr), 3 an unreadable SQLite store.
"""

from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import re
import secrets
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

VERSION = "0.2.0"
AGENTS = ("claude-code", "codex", "opencode", "antigravity", "pi", "mca")
DISPLAY = {
    "claude-code": "Claude Code",
    "codex": "Codex",
    "opencode": "OpenCode",
    "antigravity": "Antigravity",
    "pi": "Pi",
    "mca": "mca",
}
# Env vars each agent injects into the shell its tools run in, best first.
SESSION_ENV = {
    "claude-code": ("CLAUDE_CODE_SESSION_ID",),
    "codex": ("CODEX_THREAD_ID", "CODEX_SESSION_ID"),
    "opencode": ("OPENCODE_SESSION_ID",),
    "antigravity": ("ANTIGRAVITY_CONVERSATION_ID",),
    "pi": ("PI_SESSION_FILE", "PI_SESSION_ID"),
    "mca": ("MCA_SESSION_ID", "MCA_SESSION_FILE"),
}
PRESENCE_ENV = {
    "claude-code": ("CLAUDECODE",),
    "codex": (),
    "opencode": ("OPENCODE", "OPENCODE_PID"),
    "antigravity": ("ANTIGRAVITY_PROJECT_ID",),
    "pi": (),
    "mca": (),
}
MARKER_PREFIX = "takeout-marker-"


class TakeoutError(Exception):
    """User-facing failure with a clear message."""


# --------------------------------------------------------------------------- model


@dataclass
class Event:
    # user | assistant | thinking | tool_call | tool_result | system | compaction | error
    # | note (one line, both files) | event (one line, transcript only)
    kind: str
    text: str = ""
    name: str = ""
    ts: str = ""
    call_id: str = ""
    is_error: bool = False


@dataclass
class SessionRef:
    agent: str
    id: str
    title: str = ""
    cwd: str = ""
    updated: str = ""
    path: str = ""


@dataclass
class Session:
    agent: str
    id: str
    title: str = ""
    cwd: str = ""
    created: str = ""
    updated: str = ""
    events: list[Event] = field(default_factory=list)
    raw_files: list[Path] = field(default_factory=list)  # copied verbatim into raw/
    raw_dirs: list[Path] = field(default_factory=list)
    raw_generated: dict[str, str] = field(default_factory=dict)  # name -> content
    extra: dict[str, Any] = field(default_factory=dict)
    # Facts for SUMMARY.md that only the agent's own records hold (filled by adapters that have them).
    links: list[tuple[str, str]] = field(default_factory=list)  # (url, how it came up)
    changed_files: list[str] = field(default_factory=list)
    commits: list[dict] = field(default_factory=list)
    usage: dict[str, Any] = field(default_factory=dict)


# --------------------------------------------------------------------------- helpers


def home() -> Path:
    return Path(os.path.expanduser("~"))


def to_iso(value: Any) -> str:
    """Normalise ms/s epoch numbers or ISO-ish strings to ISO 8601 UTC."""
    if value in (None, "", 0):
        return ""
    try:
        if isinstance(value, (int, float)):
            secs = value / 1000 if value > 1e11 else value
            return dt.datetime.fromtimestamp(secs, tz=dt.timezone.utc).isoformat(timespec="seconds")
        text = str(value).strip().replace("Z", "+00:00").replace(" ", "T", 1)
        text = re.sub(r"(\.\d{6})\d+", r"\1", text)
        parsed = dt.datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc).isoformat(timespec="seconds")
    except (ValueError, OverflowError, OSError):
        return str(value)


def local_display(iso: str) -> str:
    if not iso:
        return ""
    try:
        return dt.datetime.fromisoformat(iso).astimezone().strftime("%Y-%m-%d %H:%M")
    except ValueError:
        return iso


def mtime_iso(path: Path) -> str:
    try:
        return to_iso(path.stat().st_mtime)
    except OSError:
        return ""


def as_text(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    try:
        return json.dumps(value, indent=2, ensure_ascii=False)
    except (TypeError, ValueError):
        return str(value)


def pretty_json_string(value: Any) -> str:
    """Arguments often arrive as a JSON string; pretty-print when possible."""
    if isinstance(value, str):
        try:
            return json.dumps(json.loads(value), indent=2, ensure_ascii=False)
        except (ValueError, TypeError):
            return value
    return as_text(value)


def first_line(text: str, limit: int = 70) -> str:
    line = " ".join(text.split())
    return line if len(line) <= limit else line[: limit - 1].rstrip() + "…"


def prompt_title(text: str, limit: int = 60) -> str:
    """Title for an untitled chat: the first sentence of its first prompt, kept short."""
    line = " ".join((text or "").split())
    match = re.match(r"(.{12,}?[.?!])(?:\s|$)", line)
    return first_line(match.group(1) if match else line, limit)


SYSTEM_REMINDER_RE = re.compile(r"<system-reminder>[\s\S]*?</system-reminder>", re.IGNORECASE)


def strip_injected(text: str) -> str:
    return SYSTEM_REMINDER_RE.sub("", text).strip()


def read_bytes_maybe_zst(path: Path) -> bytes:
    data = path.read_bytes()
    if path.suffix != ".zst":
        return data
    try:  # Python 3.14+
        from compression import zstd  # type: ignore

        return zstd.decompress(data)
    except ImportError:
        pass
    exe = shutil.which("zstd")
    if not exe:
        raise TakeoutError(f"{path} is zstd-compressed; install `zstd` or use Python 3.14+ to read it.")
    proc = subprocess.run([exe, "-dc", str(path)], capture_output=True, check=False)
    if proc.returncode != 0:
        raise TakeoutError(f"zstd failed on {path}: {proc.stderr.decode(errors='replace').strip()}")
    return proc.stdout


def read_jsonl(path: Path) -> Iterator[dict]:
    for line in read_bytes_maybe_zst(path).decode("utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            yield record


@contextlib.contextmanager
def sqlite_snapshot(db_path: Path) -> Iterator[sqlite3.Connection]:
    """Copy db + -wal + -shm to a temp dir and open the copy (live DBs keep new rows in the WAL)."""
    if not db_path.is_file():
        raise TakeoutError(f"Database not found: {db_path}")
    tmp = Path(tempfile.mkdtemp(prefix="takeout-db-"))
    try:
        target = tmp / db_path.name
        shutil.copy2(db_path, target)
        for suffix in ("-wal", "-shm"):
            side = db_path.with_name(db_path.name + suffix)
            if side.is_file():
                shutil.copy2(side, tmp / side.name)
        conn = sqlite3.connect(str(target))
        conn.row_factory = sqlite3.Row
        try:
            yield conn
        finally:
            conn.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def file_contains(path: Path, needle: bytes) -> bool:
    try:
        with path.open("rb") as fh:
            return needle in fh.read()
    except OSError:
        return False


def newest_first(paths: list[Path]) -> list[Path]:
    def key(p: Path) -> float:
        try:
            return p.stat().st_mtime
        except OSError:
            return 0.0

    return sorted(paths, key=key, reverse=True)


# --------------------------------------------------------------------------- protobuf (schema-less)


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if i >= len(buf):
            raise ValueError("truncated varint")
        byte = buf[i]
        i += 1
        result |= (byte & 0x7F) << shift
        shift += 7
        if byte < 0x80:
            return result, i
        if shift > 70:
            raise ValueError("varint too long")


def pb_fields(buf: bytes) -> Iterator[tuple[int, int, Any]]:
    i = 0
    while i < len(buf):
        key, i = _varint(buf, i)
        num, wire = key >> 3, key & 7
        if num == 0:
            raise ValueError("field 0")
        if wire == 0:
            val, i = _varint(buf, i)
            yield num, wire, val
        elif wire == 1:
            i += 8
        elif wire == 5:
            i += 4
        elif wire == 2:
            size, i = _varint(buf, i)
            if i + size > len(buf):
                raise ValueError("truncated bytes")
            yield num, wire, buf[i : i + size]
            i += size
        else:
            raise ValueError(f"unsupported wire type {wire}")


def pb_get(buf: bytes, path: tuple[int, ...]) -> list[bytes]:
    """Follow a field-number path; intermediate levels are messages, the leaf is raw bytes."""
    current = [buf]
    for num in path:
        nxt: list[bytes] = []
        for chunk in current:
            try:
                nxt.extend(v for n, w, v in pb_fields(chunk) if n == num and w == 2)
            except ValueError:
                continue
        current = nxt
    return current


def pb_timestamp(buf: bytes, path: tuple[int, ...]) -> str:
    """Read a google.protobuf.Timestamp (field 1 = seconds) at path as ISO 8601."""
    for value in pb_get(buf, path):
        try:
            seconds = next((v for n, w, v in pb_fields(value) if n == 1 and w == 0), 0)
        except ValueError:
            continue
        if 1_000_000_000 < seconds < 4_000_000_000:
            return to_iso(seconds)
    return ""


def pb_str(buf: bytes, path: tuple[int, ...]) -> str:
    for value in pb_get(buf, path):
        text = value.decode("utf-8", errors="replace")
        if text.strip():
            return text
    return ""


# --------------------------------------------------------------------------- adapters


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


# ---- Claude Code ---------------------------------------------------------------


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


# ---- Codex ---------------------------------------------------------------------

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


# ---- OpenCode ------------------------------------------------------------------


class OpenCode(Adapter):
    agent = "opencode"

    def __init__(self) -> None:
        base = os.environ.get("XDG_DATA_HOME") or str(home() / ".local" / "share")
        self.root = Path(base) / "opencode"

    @property
    def db(self) -> Path:
        main = self.root / "opencode.db"
        if main.is_file():
            return main
        others = newest_first(list(self.root.glob("opencode*.db")))
        return others[0] if others else main

    def available(self) -> bool:
        return self.db.is_file()

    def list(self) -> list[SessionRef]:
        if not self.available():
            return []
        with sqlite_snapshot(self.db) as conn:
            rows = conn.execute("SELECT * FROM session ORDER BY time_updated DESC").fetchall()
        return [
            SessionRef(self.agent, r["id"], r["title"] or "", r["directory"] or "", to_iso(r["time_updated"]), str(self.db))
            for r in rows
            if not (r["parent_id"] if "parent_id" in r.keys() else None)
        ]

    def load(self, session_id: str) -> Session:
        if not self.available():
            raise TakeoutError(f"OpenCode database not found under {self.root}")
        with sqlite_snapshot(self.db) as conn:
            row = conn.execute("SELECT * FROM session WHERE id = ?", (session_id,)).fetchone()
            if row is None:
                raise TakeoutError(f"No OpenCode session {session_id} in {self.db}")
            messages = conn.execute(
                "SELECT id, data FROM message WHERE session_id = ? ORDER BY time_created, id", (session_id,)
            ).fetchall()
            parts = conn.execute(
                "SELECT id, message_id, data FROM part WHERE session_id = ? ORDER BY time_created, id", (session_id,)
            ).fetchall()
            children = [
                r["id"] for r in conn.execute("SELECT id FROM session WHERE parent_id = ?", (session_id,)).fetchall()
            ]
        info = {k: row[k] for k in row.keys()}
        sess = Session(
            self.agent,
            session_id,
            title=info.get("title") or "",
            cwd=info.get("directory") or "",
            created=to_iso(info.get("time_created")),
            updated=to_iso(info.get("time_updated")),
        )
        if children:
            sess.extra["child_sessions"] = children
        by_message: dict[str, list[dict]] = {}
        for part in parts:
            with contextlib.suppress(ValueError):
                data = json.loads(part["data"])
                data.setdefault("id", part["id"])
                by_message.setdefault(part["message_id"], []).append(data)
        exported = {"info": info, "messages": []}
        for message in messages:
            try:
                minfo = json.loads(message["data"])
            except ValueError:
                continue
            minfo.setdefault("id", message["id"])
            mparts = by_message.get(message["id"], [])
            exported["messages"].append({"info": minfo, "parts": mparts})
            role = minfo.get("role")
            ts = to_iso((minfo.get("time") or {}).get("created"))
            if role == "assistant" and minfo.get("modelID"):
                model = f"{minfo.get('providerID', '')}/{minfo['modelID']}".strip("/")
                sess.extra.setdefault("models", [])
                if model not in sess.extra["models"]:
                    sess.extra["models"].append(model)
            for part in mparts:
                self._part_events(sess, role, part, ts)
        sess.raw_generated["opencode-export.json"] = json.dumps(exported, indent=2, ensure_ascii=False)
        sess.extra["database"] = str(self.db)
        return sess

    @staticmethod
    def _part_events(sess: Session, role: str | None, part: dict, ts: str) -> None:
        ptype = part.get("type")
        if ptype == "text":
            text = (part.get("text") or "").strip()
            if not text:
                return
            if part.get("synthetic"):
                sess.events.append(Event("system", text, ts=ts))
            else:
                sess.events.append(Event("user" if role == "user" else "assistant", text, ts=ts))
        elif ptype == "reasoning" and (part.get("text") or "").strip():
            sess.events.append(Event("thinking", part["text"], ts=ts))
        elif ptype == "tool":
            state = part.get("state") or {}
            call_id = part.get("callID", "")
            name = part.get("tool", "")
            sess.events.append(Event("tool_call", as_text(state.get("input")), name, ts, call_id))
            if state.get("status") == "error":
                sess.events.append(Event("tool_result", as_text(state.get("error")), name, ts, call_id, True))
            elif "output" in state:
                sess.events.append(Event("tool_result", as_text(state.get("output")), name, ts, call_id))
        elif ptype == "file":
            label = part.get("filename") or part.get("url") or "file"
            sess.events.append(Event("user" if role == "user" else "system", f"[attached: {label}]", ts=ts))
        elif ptype == "patch":
            files = ", ".join(part.get("files") or [])
            sess.events.append(Event("system", f"Patch applied: {files}", ts=ts))
        elif ptype == "compaction":
            sess.events.append(Event("compaction", "Context was compacted.", ts=ts))
        elif ptype in ("subtask", "agent"):
            sess.events.append(Event("system", f"{ptype}: {as_text(part.get('description') or part.get('name') or part)}", ts=ts))

    def find_marker(self, token: str) -> str | None:
        if not self.available():
            return None
        with sqlite_snapshot(self.db) as conn:
            row = conn.execute(
                "SELECT session_id FROM part WHERE instr(data, ?) > 0 ORDER BY time_created DESC LIMIT 1", (token,)
            ).fetchone()
        return row["session_id"] if row else None


# ---- Antigravity ---------------------------------------------------------------

AG_USER, AG_MODEL, AG_TOOL, AG_SYSTEM, AG_ERROR, AG_COMPACT = 14, 15, 132, 101, 17, 23


class Antigravity(Adapter):
    agent = "antigravity"

    def __init__(self) -> None:
        self.root = Path(os.environ.get("ANTIGRAVITY_DATA_DIR") or home() / ".gemini" / "antigravity")

    def available(self) -> bool:
        return (self.root / "conversations").is_dir()

    def _summaries(self) -> dict[str, dict]:
        db = self.root / "conversation_summaries.db"
        if not db.is_file():
            return {}
        try:
            with sqlite_snapshot(db) as conn:
                rows = conn.execute("SELECT * FROM conversation_summaries").fetchall()
        except sqlite3.Error:
            return {}
        return {r["conversation_id"]: {k: r[k] for k in r.keys() if k != "raw_summary"} for r in rows}

    @staticmethod
    def _workspace(summary: dict) -> str:
        try:
            uris = json.loads(summary.get("workspace_uris") or "[]")
        except ValueError:
            uris = []
        uri = uris[0] if uris else ""
        return uri[len("file://") :] if uri.startswith("file://") else uri

    def list(self) -> list[SessionRef]:
        if not self.available():
            return []
        summaries = self._summaries()
        refs = []
        for path in newest_first(list((self.root / "conversations").glob("*.db"))):
            sid = path.stem
            summary = summaries.get(sid, {})
            if summary.get("parent_conversation_id"):
                continue  # browser/sub-agent conversations
            refs.append(
                SessionRef(
                    self.agent,
                    sid,
                    summary.get("title") or prompt_title(summary.get("preview") or ""),
                    self._workspace(summary),
                    to_iso(summary.get("last_modified_time")) or mtime_iso(path),
                    str(path),
                )
            )
        return refs

    def load(self, session_id: str) -> Session:
        db = self.root / "conversations" / f"{session_id}.db"
        if not db.is_file():
            raise TakeoutError(f"No Antigravity conversation {session_id} under {self.root / 'conversations'}")
        summary = self._summaries().get(session_id, {})
        sess = Session(
            self.agent,
            session_id,
            title=summary.get("title") or "",
            cwd=self._workspace(summary),
            updated=to_iso(summary.get("last_modified_time")) or mtime_iso(db),
        )
        with sqlite_snapshot(db) as conn:
            steps = conn.execute("SELECT idx, step_type, step_payload FROM steps ORDER BY idx").fetchall()
        brain = self.root / "brain" / session_id
        for idx, step_type, payload in ((s["idx"], s["step_type"], s["step_payload"] or b"") for s in steps):
            ts = pb_timestamp(payload, (5, 1))
            if ts and not sess.created:
                sess.created = ts
            if step_type == AG_USER:
                text = pb_str(payload, (19, 2))
                if text:
                    sess.events.append(Event("user", text, ts=ts))
            elif step_type == AG_MODEL:
                thinking = pb_str(payload, (20, 3))
                if thinking:
                    sess.events.append(Event("thinking", thinking, ts=ts))
                text = pb_str(payload, (20, 1))
                if text:
                    sess.events.append(Event("assistant", text, ts=ts))
            elif step_type == AG_TOOL:
                name = pb_str(payload, (5, 4, 2)) or "tool"
                call_id = pb_str(payload, (5, 4, 1))
                sess.events.append(Event("tool_call", pretty_json_string(pb_str(payload, (5, 4, 3))), name, ts, call_id))
                output = self._tool_output(payload)
                if not output:
                    out_file = brain / ".system_generated" / "steps" / str(idx) / "output.txt"
                    if out_file.is_file():
                        output = out_file.read_text(encoding="utf-8", errors="replace")
                if output:
                    sess.events.append(Event("tool_result", output, name, ts, call_id))
            elif step_type == AG_SYSTEM:
                text = pb_str(payload, (114, 1))
                if text:
                    sess.events.append(Event("system", text, ts=ts))
            elif step_type == AG_COMPACT:
                sess.events.append(Event("compaction", pb_str(payload, (30, 5)) or "Context was compacted.", ts=ts))
            elif step_type == AG_ERROR:
                sess.events.append(Event("error", pb_str(payload, (24, 3, 2)) or pb_str(payload, (24, 3, 1)), ts=ts))
        if not sess.title:
            sess.title = prompt_title(next((e.text for e in sess.events if e.kind == "user"), ""))
        for suffix in ("", "-wal", "-shm"):
            side = db.with_name(db.name + suffix)
            if side.is_file():
                sess.raw_files.append(side)
        if brain.is_dir():
            artifacts = sorted(p for p in brain.glob("*.md") if p.is_file())
            sess.raw_files.extend(artifacts)
            if artifacts:
                sess.extra["brain_artifacts"] = [p.name for p in artifacts]
        sess.raw_generated["conversation-summary.json"] = json.dumps(summary, indent=2, ensure_ascii=False, default=str)
        return sess

    def session_file(self, session_id: str) -> Path | None:
        db = self.root / "conversations" / f"{session_id}.db"
        return db if db.is_file() else None

    @staticmethod
    def _tool_output(payload: bytes) -> str:
        try:
            top = [(n, v) for n, w, v in pb_fields(payload) if w == 2 and n != 5]
        except ValueError:
            return ""
        for num, _ in top:
            text = pb_str(payload, (num, 2, 1))
            if text:
                return text
        return ""

    def find_marker(self, token: str) -> str | None:
        if not self.available():
            return None
        needle = token.encode()
        for db in newest_first(list((self.root / "conversations").glob("*.db")))[:12]:
            with contextlib.suppress(sqlite3.Error, TakeoutError):
                with sqlite_snapshot(db) as conn:
                    hit = conn.execute("SELECT 1 FROM steps WHERE instr(step_payload, ?) > 0 LIMIT 1", (needle,)).fetchone()
                if hit:
                    return db.stem
        return None


# ---- Pi ------------------------------------------------------------------------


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


# ---- mca (minimal-coding-agent) ------------------------------------------------


class Mca(Adapter):
    agent = "mca"

    def __init__(self) -> None:
        explicit = os.environ.get("MCA_DATA_DIR")
        base = os.environ.get("XDG_DATA_HOME") or str(home() / ".local" / "share")
        self.root = Path(explicit) if explicit else Path(base) / "mca"

    def available(self) -> bool:
        return (self.root / "sessions").is_dir()

    def _files(self) -> list[Path]:
        return newest_first(list((self.root / "sessions").glob("*/*.jsonl"))) if self.available() else []

    def _index(self) -> dict[str, dict]:
        index: dict[str, dict] = {}
        path = self.root / "index.jsonl"
        if path.is_file():
            for record in read_jsonl(path):
                if record.get("id"):
                    index[record["id"]] = record  # the last line per id wins
        return index

    def _path(self, session_id: str) -> Path:
        candidate = Path(session_id)
        if candidate.suffix == ".jsonl" and candidate.is_file():
            return candidate
        matches = list((self.root / "sessions").glob(f"*/{session_id}*.jsonl")) if self.available() else []
        if not matches:
            raise TakeoutError(f"No mca session {session_id} under {self.root / 'sessions'}")
        return newest_first(matches)[0]

    def list(self) -> list[SessionRef]:
        index = self._index()
        refs = []
        for path in self._files():
            entry = index.get(path.stem, {})
            refs.append(
                SessionRef(
                    self.agent, path.stem, entry.get("title") or "", entry.get("cwd") or "",
                    to_iso(entry.get("updated")) or mtime_iso(path), str(path),
                )
            )
        return refs

    def _blob_text(self, value: Any) -> str:
        if isinstance(value, dict) and value.get("blob"):
            blob = self.root / "blobs" / str(value["blob"])
            if blob.is_file():
                return blob.read_text(encoding="utf-8", errors="replace")
            return f"[blob {value['blob']} not found]"
        if isinstance(value, list):
            return "\n".join(
                p.get("text", "") if p.get("type") == "text" else "[image]" for p in value if isinstance(p, dict)
            )
        return as_text(value)

    PERMISSION_DECISIONS = {"once": "allowed once", "session": "allowed for the session", "deny": "denied"}
    PR_VIEWS = {"pr", "reviews", "checks", "diff"}

    def load(self, session_id: str) -> Session:
        path = self._path(session_id)
        entry = self._index().get(path.stem, {})
        sess = Session(self.agent, path.stem, title=entry.get("title") or "", cwd=entry.get("cwd") or "", updated=mtime_iso(path))
        sess.raw_files.append(path)
        names: dict[str, str] = {}
        remote = ""
        mode = ""
        head = ""  # the commit the current task began on
        moves: list[tuple[str, str]] = []
        changed: dict[str, None] = {}
        costs: dict[str, tuple[float, str]] = {}  # responseId (or line) -> (cost, currency); late_cost replaces
        tokens = {"prompt": 0, "completion": 0, "cached": 0, "reasoning": 0}
        requests = 0

        def add_cost(key: str, item: dict) -> None:
            if isinstance(item.get("cost"), (int, float)):
                costs[key] = (float(item["cost"]), str(item.get("currency") or "USD"))

        def add_usage(item: dict) -> None:
            usage = item.get("usage") or {}
            for name in tokens:
                value = usage.get(f"{name}Tokens")
                tokens[name] += value if isinstance(value, int) else 0

        for record in read_jsonl(path):
            kind = record.get("type")
            ts = to_iso(record.get("t"))
            line_key = f"line:{record.get('seq')}"
            if kind == "session":
                sess.cwd = record.get("cwd") or sess.cwd
                sess.created = ts
                git = record.get("git") or {}
                if isinstance(git, dict):
                    if git.get("branch"):
                        sess.extra["git_branch"] = git["branch"]
                    remote = str(git.get("remote") or "")
                if record.get("mca"):
                    sess.extra["agent_version"] = record["mca"]
                mode = str(record.get("mode") or "")
            elif kind == "prompt" and (record.get("text") or "").strip():
                new_mode = str(record.get("mode") or "")
                if new_mode and mode and new_mode != mode:
                    sess.events.append(Event("note", f"Switched to {new_mode.capitalize()} mode.", ts=ts))
                mode = new_mode or mode
                if new_mode:
                    sess.extra.setdefault("modes", [])
                    if new_mode not in sess.extra["modes"]:
                        sess.extra["modes"].append(new_mode)
                head = str(record.get("head") or head)
                sess.events.append(Event("user", record["text"], ts=ts))
            elif kind == "instructions":
                self._instructions(sess, record, ts)
            elif kind == "request":
                requests += 1
                add_usage(record)
                add_cost(str(record.get("responseId") or line_key), record)
                msg = record.get("message") or {}
                model = f"{record.get('provider', '')}/{record.get('model', '')}".strip("/")
                if model:
                    sess.extra.setdefault("models", [])
                    if model not in sess.extra["models"]:
                        sess.extra["models"].append(model)
                if (record.get("notice") or "").strip():
                    sess.events.append(Event("note", record["notice"].strip(), ts=ts))
                if (msg.get("reasoning") or "").strip():
                    sess.events.append(Event("thinking", msg["reasoning"], ts=ts))
                if isinstance(msg.get("content"), str) and msg["content"].strip():
                    sess.events.append(Event("assistant", msg["content"], ts=ts))
                for call in msg.get("tool_calls") or []:
                    fn = call.get("function") or {}
                    names[call.get("id", "")] = fn.get("name", "")
                    sess.events.append(Event("tool_call", pretty_json_string(fn.get("arguments")), fn.get("name", ""), ts, call.get("id", "")))
                    self._github_link(sess, fn, remote)
                if record.get("partial"):
                    sess.events.append(Event("error", f"Reply cut off ({record.get('finishReason', 'interrupted')})", ts=ts))
            elif kind == "message":
                msg = record.get("message") or {}
                if msg.get("role") == "tool":
                    call_id = msg.get("tool_call_id", "")
                    sess.events.append(Event("tool_result", self._blob_text(msg.get("content")), names.get(call_id, ""), ts, call_id))
            elif kind == "tool" and record.get("ok") is False:
                for ev in reversed(sess.events):
                    if ev.kind == "tool_result" and ev.call_id == record.get("callId"):
                        ev.is_error = True
                        break
            elif kind == "permission":
                decision = str(record.get("decision") or "")
                said = self.PERMISSION_DECISIONS.get(decision, f"approved ({decision})" if decision else "answered")
                sess.events.append(Event("event", f"Permission: {record.get('tool', 'tool')} `{record.get('resource', '')}` — {said}", ts=ts))
            elif kind == "compaction":
                for i, item in enumerate(record.get("requests") or []):
                    add_usage(item)
                    add_cost(str(item.get("responseId") or f"{line_key}:{i}"), item)
                    requests += 1
                if record.get("error"):
                    continue
                if record.get("stage") == "summary":
                    text = self._blob_text((record.get("message") or {}).get("content"))
                    sess.events.append(Event("compaction", text or "Earlier messages were summarized.", ts=ts))
                else:
                    count = len(record.get("masked") or [])
                    sess.events.append(Event("event", f"Context: {count} older tool output(s) cleared to save space.", ts=ts))
            elif kind == "late_cost" and record.get("responseId"):
                prior = costs.get(str(record["responseId"]))
                add_cost(str(record["responseId"]), {**record, "currency": prior[1] if prior else "USD"})
            elif kind == "model":
                model = record.get("model") or {}
                name = (model.get("alias") or model.get("id")) if isinstance(model, dict) else model
                label = "/".join(str(part) for part in (record.get("provider"), name) if part)
                sess.events.append(Event("event", f"Model changed to {label}", ts=ts))
            elif kind == "effort" and record.get("effort"):
                sess.events.append(Event("event", f"Effort changed to {record['effort']}", ts=ts))
            elif kind == "images_omitted":
                sess.events.append(Event("event", f"{record.get('count', 'Some')} older image(s) left out of the request", ts=ts))
            elif kind == "title" and record.get("title"):
                sess.title = record["title"]
                add_cost(line_key, record)
            elif kind == "task_end":
                status = record.get("status")
                if status in ("canceled", "error"):
                    sess.events.append(Event("system", f"Task ended: {status} {record.get('error') or record.get('message') or ''}".strip(), ts=ts))
                if record.get("kept") and record.get("reason"):
                    sess.events.append(Event("note", f"Task stopped ({record['reason']}); its work so far was kept.", ts=ts))
                files = self._patch_files(record.get("patch")) + [str(p) for p in record.get("untracked") or []]
                if files:
                    shown = ", ".join(f"`{f}`" for f in files[:8]) + (f" and {len(files) - 8} more" if len(files) > 8 else "")
                    sess.events.append(Event("event", f"This task changed {len(files)} file(s): {shown}", ts=ts))
                    changed.update(dict.fromkeys(files))
                after = str(record.get("head") or "")
                if head and after and after != head:
                    moves.append((head, after))
                head = after or head

        sess.changed_files = list(changed)
        sess.commits = [self._commits(sess.cwd, before, after) for before, after in moves]
        if requests:
            totals: dict[str, float] = {}
            for cost, currency in costs.values():
                totals[currency] = totals.get(currency, 0.0) + cost
            sess.usage = {
                "requests": requests,
                "tokens": tokens,
                "cost": {currency: round(total, 4) for currency, total in totals.items()},
                "cost_note": "as mca recorded it (provider-reported or mca's estimate), including title and compaction requests",
            }
        if not sess.title:
            sess.title = prompt_title(next((e.text for e in sess.events if e.kind == "user"), ""))
        return sess

    @staticmethod
    def _instructions(sess: Session, record: dict, ts: str) -> None:
        """Skills the person started (`/skill`, `$name`, `--skill`) and instruction files that joined
        the context. A skill the model loaded itself already shows as its `skill` tool call."""
        trigger = str(record.get("trigger") or "")
        for item in record.get("files") or []:
            path = str(item.get("path") or "")
            if not path:
                continue
            if Path(path).name == "SKILL.md":
                if trigger == "user":
                    sess.events.append(Event("note", f"Skill loaded by the user: {Path(path).parent.name}", ts=ts))
            elif item.get("skipped"):
                sess.events.append(Event("event", f"Instructions skipped: `{path}` ({item['skipped']})", ts=ts))
            else:
                sess.events.append(Event("event", f"Instructions loaded: `{path}`", ts=ts))

    def _github_link(self, sess: Session, fn: dict, remote: str) -> None:
        """mca's GitHub tools name a pull request or issue by number; turn that into its URL."""
        if not str(fn.get("name", "")).startswith("github"):
            return
        try:
            args = json.loads(fn.get("arguments") or "{}")
        except (ValueError, TypeError):
            return
        number = args.get("number") if isinstance(args, dict) else None
        if not isinstance(number, int) or isinstance(number, bool):
            return
        repo = str(args.get("repository") or "").strip("/")
        if repo.count("/") == 1:
            repo = f"github.com/{repo}"
        elif not repo and remote.startswith("github.com/"):
            repo = remote
        if repo.count("/") != 2:
            return
        section = "issues" if args.get("view") == "issue" else "pull"
        sess.links.append((f"https://{repo}/{section}/{number}", str(fn.get("name"))))

    def _patch_files(self, ref: Any) -> list[str]:
        if not (isinstance(ref, dict) and ref.get("blob")):
            return []
        text = self._blob_text(ref)
        return list(dict.fromkeys(re.findall(r"^diff --git a/.+? b/(.+)$", text, re.M)))

    @staticmethod
    def _commits(cwd: str, before: str, after: str) -> dict:
        """The commits a task added (`git log before..after` in the chat's folder, read-only), when Git can say."""
        move: dict[str, Any] = {"from": before, "to": after}
        if cwd and Path(cwd).is_dir():
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                proc = subprocess.run(
                    ["git", "-C", cwd, "log", "--format=%h %s", "-n", "20", f"{before}..{after}"],
                    capture_output=True, text=True, check=False, timeout=5,
                )
                if proc.returncode == 0:
                    move["commits"] = [line for line in proc.stdout.splitlines() if line.strip()]
        return move

    def find_marker(self, token: str) -> str | None:
        needle = token.encode()
        for path in self._files()[:40]:
            if file_contains(path, needle):
                return path.stem
        return None


ADAPTERS: dict[str, type[Adapter]] = {
    "claude-code": ClaudeCode,
    "codex": Codex,
    "opencode": OpenCode,
    "antigravity": Antigravity,
    "pi": Pi,
    "mca": Mca,
}


def adapter(agent: str) -> Adapter:
    if agent not in ADAPTERS:
        raise TakeoutError(f"Unknown agent {agent!r}; choose one of: {', '.join(AGENTS)}")
    return ADAPTERS[agent]()


# --------------------------------------------------------------------------- detection


def _process_chain(limit: int = 30) -> list[tuple[str, str]]:
    """(comm, args) for this process's ancestors, nearest first. Empty if `ps` is unavailable."""
    chain: list[tuple[str, str]] = []
    pid = os.getppid()
    for _ in range(limit):
        if pid <= 1:
            break
        try:
            out = subprocess.run(
                ["ps", "-o", "ppid=", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True, check=False, timeout=5
            ).stdout.strip()
            args = subprocess.run(
                ["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True, check=False, timeout=5
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            break
        if not out:
            break
        ppid_text, _, comm = out.partition(" ")
        chain.append((comm.strip(), args))
        try:
            pid = int(ppid_text)
        except ValueError:
            break
    return chain


def agent_from_process(comm: str, args: str) -> str | None:
    base = os.path.basename(comm).lower()
    if base == "claude" or base.startswith("claude-code"):
        return "claude-code"
    if base.startswith("codex"):
        return "codex"
    if base.startswith("opencode"):
        return "opencode"
    if base.startswith("language_server") or base == "antigravity" or "antigravity.app" in comm.lower():
        return "antigravity"
    if base == "mca" or re.search(r"(?:^|[/\s])mca(?:\s|$)|minimal-coding-agent/dist/cli\.js", args):
        return "mca"
    if base == "pi" or re.search(r"(?:^|[/\s])pi(?:\s|$)|pi-coding-agent|@earendil-works/pi", args):
        return "pi"
    return None


def _tail(path: Path, size: int = 262_144) -> bytes:
    try:
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - size))
            return fh.read()
    except OSError:
        return b""


def _innermost_by_activity(agents: list[str]) -> str | None:
    """Nested agents (e.g. Codex started from a Claude Code terminal) leave several session vars set,
    and sandboxes may block `ps`. The agent running this command logged the command moments ago, while
    the outer agent is blocked waiting on it, so pick the chat log that mentions takeout and was
    written last."""
    scored: list[tuple[float, str]] = []
    for agent in agents:
        impl = adapter(agent)
        value = next((os.environ[v] for v in SESSION_ENV[agent] if os.environ.get(v)), "")
        path = impl.session_file(impl.resolve_env_id(value)) if value else None
        if path is None or not path.is_file():
            continue
        candidates = [path] + [path.with_name(path.name + s) for s in ("-wal",) if path.with_name(path.name + s).is_file()]
        if not any(b"takeout" in _tail(p) for p in candidates):
            continue
        scored.append((max(p.stat().st_mtime for p in candidates), agent))
    if not scored:
        return None
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.5:
        return None  # too close to call
    return scored[0][1]


def detect_agent(explicit: str | None = None) -> tuple[str, str]:
    if explicit:
        return explicit, "flag"
    for comm, args in _process_chain():
        found = agent_from_process(comm, args)
        if found:
            return found, "process"
    with_ids = [a for a in AGENTS if any(os.environ.get(v) for v in SESSION_ENV[a])]
    if len(with_ids) == 1:
        return with_ids[0], "env"
    if len(with_ids) > 1:
        picked = _innermost_by_activity(with_ids)
        if picked:
            return picked, "env-newest-log"
        raise TakeoutError(
            "Several agents' session variables are set (" + ", ".join(with_ids) + "), probably nested agents. "
            "Re-run with --agent <name>."
        )
    present = [a for a in AGENTS if any(os.environ.get(v) for v in PRESENCE_ENV[a])]
    if len(present) == 1:
        return present[0], "env"
    raise TakeoutError("Could not tell which coding agent is running. Re-run with --agent " + "|".join(AGENTS) + ".")


def current_session(agent: str, marker: str | None = None, cwd: str | None = None) -> tuple[str, str]:
    """Return (session_id, method). Order: env var, marker, newest chat for this folder."""
    impl = adapter(agent)
    for var in SESSION_ENV[agent]:
        value = os.environ.get(var)
        if value:
            return impl.resolve_env_id(value), f"env:{var}"
    if marker:
        found = impl.find_marker(marker)
        if found:
            return found, "marker"
    found = impl.newest_for_cwd(cwd or os.getcwd())
    if found:
        return found, "newest-in-folder"
    raise TakeoutError(
        f"Could not find the current {DISPLAY[agent]} chat. Run `takeout.py list --agent {agent}` and pass --session <id>."
    )


# --------------------------------------------------------------------------- redaction

CODE_VALUE_RE = re.compile(
    r"^(?:process\.env|os\.environ|os\.getenv|getenv|import\.meta|env\.|\$|this\.|self\.|opts?\.|options\.|config\."
    r"|settings\.|args\.|ctx\.|req\.|props\.|\[REDACTED|(?:true|false|null|none|undefined)$)",
    re.IGNORECASE,
)


def _redact_assignment(match: re.Match[str]) -> str:
    """`NAME=value` where NAME ends in a secret word. Code (env lookups, references, numbers,
    bare identifiers) is left alone so transcripts stay readable; literal values are redacted."""
    name, sep, quote, value = match.groups()
    if (
        CODE_VALUE_RE.match(value)
        or re.fullmatch(r"[A-Za-z_]+(?:\.[A-Za-z_]\w*)+", value)  # this.foo, client.apiKey
        or re.fullmatch(r"[\d_.,:]+", value)
        or re.match(r"[^A-Za-z0-9]", value)  # ++this.pos, !inside: expressions, not secrets
        or (re.fullmatch(r"[A-Za-z_][A-Za-z_\-]*", value) and not re.search(r"PASS|SECRET", name, re.IGNORECASE))
    ):
        return match.group(0)
    return f"{name}{sep}{quote}[REDACTED:secret]{quote}"


REDACTIONS: list[tuple[str, re.Pattern[str], Any]] = [
    ("private-key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"), "[REDACTED:private-key]"),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_\-]{20,}"), "[REDACTED:anthropic-key]"),
    ("openai-key", re.compile(r"\bsk-(?:proj-|svcacct-|live-|test-)?[A-Za-z0-9_\-]{20,}"), "[REDACTED:api-key]"),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{30,}|github_pat_[A-Za-z0-9_]{40,})"), "[REDACTED:github-token]"),
    ("gitlab-token", re.compile(r"\bglpat-[A-Za-z0-9_\-]{20,}"), "[REDACTED:gitlab-token]"),
    ("slack-token", re.compile(r"\bxox[abprs]-[A-Za-z0-9\-]{10,}"), "[REDACTED:slack-token]"),
    ("aws-key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), "[REDACTED:aws-key]"),
    ("google-key", re.compile(r"\bAIza[0-9A-Za-z_\-]{35}\b"), "[REDACTED:google-key]"),
    ("huggingface-token", re.compile(r"\bhf_[A-Za-z0-9]{30,}\b"), "[REDACTED:hf-token]"),
    ("npm-token", re.compile(r"\bnpm_[A-Za-z0-9]{36}\b"), "[REDACTED:npm-token]"),
    ("stripe-key", re.compile(r"\b[rs]k_(?:live|test)_[A-Za-z0-9]{16,}"), "[REDACTED:stripe-key]"),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}\.[A-Za-z0-9_\-]{10,}"), "[REDACTED:jwt]"),
    ("bearer", re.compile(r"(?i)\b(bearer)\s+[A-Za-z0-9._\-~+/]{20,}=*"), r"\1 [REDACTED:token]"),
    ("url-credentials", re.compile(r"(\b[a-z][a-z0-9+.\-]*://)[^\s:/@]+:[^\s@/]+@"), r"\1[REDACTED:credentials]@"),
    (
        "secret-assignment",
        # The name must END in the secret word: HF_TOKEN, apiKey, "password" — not max_tokens or apiKeyEnv.
        re.compile(
            r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|PASSWD|API_?KEY|ACCESS_?KEY|PRIVATE_?KEY|CREDENTIALS?))\b"
            r"([\"']?\s*[=:]\s*)([\"']?)([^\s\"'`,;(){}\[\]<>]{8,})\3"
        ),
        _redact_assignment,
    ),
]


def redact(text: str, counts: dict[str, int]) -> str:
    for kind, pattern, replacement in REDACTIONS:
        if callable(replacement):
            hits = 0

            def substitute(match: re.Match[str], fn: Any = replacement) -> str:
                nonlocal hits
                new = fn(match)
                hits += new != match.group(0)
                return new

            text = pattern.sub(substitute, text)
            n = hits
        else:
            text, n = pattern.subn(replacement, text)
        if n:
            counts[kind] = counts.get(kind, 0) + n
    return text


def redact_strings(value: Any, counts: dict[str, int]) -> Any:
    """`redact` every string inside a JSON-like value."""
    if isinstance(value, str):
        return redact(value, counts)
    if isinstance(value, list):
        return [redact_strings(v, counts) for v in value]
    if isinstance(value, dict):
        return {k: redact_strings(v, counts) for k, v in value.items()}
    return value


# --------------------------------------------------------------------------- rendering


def fence(text: str, lang: str = "") -> str:
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    ticks = "`" * max(3, longest + 1)
    return f"{ticks}{lang}\n{text.rstrip()}\n{ticks}"


def clip(text: str, limit: int) -> str:
    if limit <= 0 or len(text) <= limit:
        return text
    return text[:limit].rstrip() + f"\n… [truncated: {len(text):,} characters in total; the full text is in raw/]"


def header_block(sess: Session) -> str:
    rows = [
        ("Agent", DISPLAY[sess.agent]),
        ("Session", f"`{sess.id}`"),
        ("Folder", f"`{sess.cwd}`" if sess.cwd else ""),
        ("Started", local_display(sess.created)),
        ("Last activity", local_display(sess.updated)),
    ]
    return "\n".join(f"- **{k}:** {v}" for k, v in rows if v)


def role_heading(kind: str, ts: str) -> str:
    label = {"user": "User", "assistant": "Assistant"}[kind]
    when = local_display(ts)
    return f"## {label}" + (f" · {when}" if when else "")


FENCE_OPEN_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})")
ATX_HEADING_RE = re.compile(r"^( {0,3})(#{1,6})(?=[ \t]|$)")


def demote_headings(text: str, by: int = 2) -> str:
    """Push Markdown headings inside a message down `by` levels (capped at ######), leaving code
    blocks alone, so a reply's own `## Plan` sits below the file's `## User` / `## Assistant` turns."""
    out: list[str] = []
    fence_char, fence_len = "", 0
    for line in text.split("\n"):
        opener = FENCE_OPEN_RE.match(line)
        if fence_char:
            stripped = line.strip()
            if stripped and set(stripped) == {fence_char} and len(stripped) >= fence_len:
                fence_char = ""
        elif opener:
            fence_char, fence_len = opener.group(1)[0], len(opener.group(1))
        else:
            heading = ATX_HEADING_RE.match(line)
            if heading:
                level = min(6, len(heading.group(2)) + by)
                line = heading.group(1) + "#" * level + line[heading.end():]
        out.append(line)
    return "\n".join(out)


def body(ev: Event) -> str:
    return demote_headings(ev.text.strip())


def render_conversation(sess: Session) -> str:
    out = [f"# {sess.title or 'Untitled chat'}", "", header_block(sess), "", "---", ""]
    last_kind = None
    for ev in sess.events:
        if ev.kind not in ("user", "assistant", "compaction", "note"):
            continue
        if ev.kind in ("compaction", "note"):
            out += ["> *Earlier context was compacted here.*" if ev.kind == "compaction" else f"> **Note:** {ev.text.strip()}", ""]
            last_kind = None
            continue
        if ev.kind != last_kind:
            out += [role_heading(ev.kind, ev.ts), ""]
        out += [body(ev), ""]
        last_kind = ev.kind
    return "\n".join(out).rstrip() + "\n"


def render_transcript(sess: Session, max_tool_chars: int) -> str:
    out = [f"# {sess.title or 'Untitled chat'} (full transcript)", "", header_block(sess), "", "---", ""]
    last_kind = None
    for ev in sess.events:
        if ev.kind in ("user", "assistant"):
            if ev.kind != last_kind:
                out += [role_heading(ev.kind, ev.ts), ""]
            out += [body(ev), ""]
        elif ev.kind == "note":
            out += [f"> **Note:** {ev.text.strip()}", ""]
        elif ev.kind == "event":
            out += [f"> {ev.text.strip()}", ""]
        elif ev.kind == "thinking":
            out += ["<details><summary>Thinking</summary>", "", body(ev), "", "</details>", ""]
        elif ev.kind == "tool_call":
            out += [f"**Tool call:** `{ev.name or 'tool'}`", "", fence(clip(ev.text, max_tool_chars)), ""]
        elif ev.kind == "tool_result":
            label = "Tool error" if ev.is_error else "Tool result"
            out += [f"**{label}:** `{ev.name or 'tool'}`", "", fence(clip(ev.text, max_tool_chars) or "(no output)"), ""]
        elif ev.kind == "system":
            out += ["<details><summary>System message</summary>", "", fence(clip(ev.text, max_tool_chars)), "", "</details>", ""]
        elif ev.kind == "compaction":
            out += ["<details><summary>Context compacted</summary>", "", body(ev), "", "</details>", ""]
        elif ev.kind == "error":
            out += [f"> **Error:** {first_line(ev.text, 400)}", ""]
        last_kind = ev.kind if ev.kind in ("user", "assistant") else None
    return "\n".join(out).rstrip() + "\n"


# --------------------------------------------------------------------------- summary facts

URL_RE = re.compile(r"https?://[^\s<>\"'`)\]}|\\]+")
LINK_LIMIT = 60
FILE_LIMIT = 200
# Tools that create or change files, by lowercase name across agents, and where they keep the path.
WRITE_TOOLS = {
    "edit", "write", "multiedit", "notebookedit", "apply_patch", "patch", "create_file", "edit_file", "write_file",
    "replace", "str_replace_editor", "str_replace_based_edit_tool",
}
PATH_KEYS = ("file_path", "filePath", "path", "notebook_path", "target_file")
PATCH_FILE_RE = re.compile(r"^\*\*\* (?:Add|Update|Delete) File: (.+?)\s*$", re.M)


def collect_links(sess: Session) -> list[dict[str, str]]:
    """URLs the chat used or named: fetched pages and other tool arguments, links in prompts and
    replies, and links the adapter derived (such as a pull request read through a GitHub tool)."""
    seen: dict[str, str] = {}

    def add(url: str, via: str) -> None:
        url = url.rstrip(".,;:!?*_'\"")
        if len(url) > 10 and url not in seen and len(seen) < LINK_LIMIT:
            seen[url] = via

    for ev in sess.events:
        if ev.kind == "tool_call":
            for url in URL_RE.findall(ev.text):
                add(url, ev.name or "tool")
        elif ev.kind in ("user", "assistant"):
            for url in URL_RE.findall(ev.text):
                add(url, ev.kind)
    for url, via in sess.links:
        add(url, via)
    return [{"url": url, "via": via} for url, via in seen.items()]


def _relative(path: str, cwd: str) -> str:
    if cwd and os.path.isabs(path):
        with contextlib.suppress(ValueError):
            rel = os.path.relpath(path, cwd)
            if not rel.startswith(".."):
                return rel
    return path


def collect_changed_files(sess: Session) -> list[str]:
    """Files the chat created or changed: the agent's own record first (mca's per-task git patches),
    then every successful file-writing tool call, relative to the chat's folder when inside it."""
    failed = {ev.call_id for ev in sess.events if ev.kind == "tool_result" and ev.is_error and ev.call_id}
    found: dict[str, None] = dict.fromkeys(sess.changed_files)
    for ev in sess.events:
        if ev.kind != "tool_call" or (ev.name or "").lower() not in WRITE_TOOLS or (ev.call_id and ev.call_id in failed):
            continue
        try:
            args = json.loads(ev.text)
        except ValueError:
            args = ev.text
        texts = [v for v in args.values() if isinstance(v, str)] if isinstance(args, dict) else [str(args)]
        if isinstance(args, dict):
            for key in PATH_KEYS:
                if isinstance(args.get(key), str) and args[key].strip():
                    found[args[key].strip()] = None
                    break
        for text in texts:
            for path in PATCH_FILE_RE.findall(text):
                found[path.strip()] = None
    return [_relative(p, sess.cwd) for p in found][:FILE_LIMIT]


def summary_facts(sess: Session) -> dict[str, Any]:
    """Everything SUMMARY.md needs that is not in the agent's memory of the chat, so writing it
    for the current chat needs no reads of the export folder."""
    start, last = local_display(sess.created), local_display(sess.updated)
    dates = f"{start} → {last}" if start and last and start != last else (start or last)
    parts = [f"**Agent:** {DISPLAY[sess.agent]}", f"**Session:** `{sess.id}`"]
    if sess.cwd:
        parts.append(f"**Folder:** `{sess.cwd}`")
    if dates:
        parts.append(f"**Dates:** {dates}")
    return {
        "header": " · ".join(parts),
        "dates_local": {"start": start, "last_activity": last},
        "links": collect_links(sess),
        "changed_files": collect_changed_files(sess),
        "commits": sess.commits,
        "usage": sess.usage,
    }


# --------------------------------------------------------------------------- export


def default_dest() -> Path:
    desktop = home() / "Desktop"
    return (desktop if desktop.is_dir() else home()) / "Agent Sessions"


def safe_name(text: str, limit: int = 80) -> str:
    text = re.sub(r"[\x00-\x1f/\\:*?\"<>|$`]+", " ", text)
    text = " ".join(text.split()).strip(" .")
    return text[:limit].rstrip(" .") or "Untitled chat"


def _exported_as(folder: Path, sess: Session) -> bool:
    with contextlib.suppress(OSError, ValueError):
        existing = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        return existing.get("agent") == sess.agent and existing.get("session_id") == sess.id
    return False


def pick_folder(dest: Path, sess: Session) -> Path:
    date = (sess.updated or sess.created or to_iso(dt.datetime.now().timestamp()))[:10]
    base = f"{DISPLAY[sess.agent]} - {safe_name(sess.title)} ({date})"
    # A re-export refreshes the chat's existing folder, even when its title or date has changed
    # since (agents often retitle a chat after its first task); it is renamed to the current name.
    previous = next((p for p in sorted(dest.iterdir()) if p.is_dir() and _exported_as(p, sess)), None) if dest.is_dir() else None
    candidate = dest / base
    n = 2
    while candidate.exists() and candidate != previous:
        if _exported_as(candidate, sess):
            return candidate
        candidate = dest / f"{base} ({n})"
        n += 1
    if previous is not None and previous != candidate:
        previous.rename(candidate)
    return candidate


def write_export(sess: Session, dest: Path, *, do_redact: bool, include_raw: bool, max_tool_chars: int, method: str) -> dict:
    folder = pick_folder(dest, sess)
    folder.mkdir(parents=True, exist_ok=True)
    counts: dict[str, int] = {}
    conversation = render_conversation(sess)
    transcript = render_transcript(sess, max_tool_chars)
    if do_redact:
        conversation = redact(conversation, {})
        transcript = redact(transcript, counts)  # the transcript is a superset, so count there
    (folder / "conversation-only.md").write_text(conversation, encoding="utf-8")
    (folder / "transcript-with-tool-logs.md").write_text(transcript, encoding="utf-8")

    raw_written: list[str] = []
    if include_raw:
        raw = folder / "raw"
        if raw.exists():
            shutil.rmtree(raw)
        raw.mkdir()
        for path in sess.raw_files:
            if path.is_file():
                shutil.copy2(path, raw / path.name)
                raw_written.append(path.name)
        for directory in sess.raw_dirs:
            if directory.is_dir():
                shutil.copytree(directory, raw / directory.name)
                raw_written.append(directory.name + "/")
        for name, content in sess.raw_generated.items():
            (raw / name).write_text(content, encoding="utf-8")
            raw_written.append(name)

    summary_path = folder / "SUMMARY.md"
    facts = summary_facts(sess)
    if do_redact:
        facts = redact_strings(facts, {})  # anything here is also in the transcript, which counts it
    previous_summary = None
    with contextlib.suppress(OSError, ValueError, AttributeError):
        previous_summary = json.loads((folder / "metadata.json").read_text(encoding="utf-8")).get("summary")
    script = str(Path(__file__).resolve())
    meta = {
        "takeout_version": VERSION,
        "exported_at": to_iso(dt.datetime.now().timestamp()),
        "agent": sess.agent,
        "agent_display": DISPLAY[sess.agent],
        "session_id": sess.id,
        "title": sess.title,
        "cwd": sess.cwd,
        "created": sess.created,
        "updated": sess.updated,
        "detection": method,
        "counts": {
            "user_messages": sum(e.kind == "user" for e in sess.events),
            "assistant_messages": sum(e.kind == "assistant" for e in sess.events),
            "tool_calls": sum(e.kind == "tool_call" for e in sess.events),
            "compactions": sum(e.kind == "compaction" for e in sess.events),
        },
        "redaction": {"enabled": do_redact, "counts": counts, "applies_to": "markdown files only; raw/ is a verbatim copy"},
        "dates_local": facts["dates_local"],
        "links": facts["links"],
        "changed_files": facts["changed_files"],
        "commits": facts["commits"],
        "usage": facts["usage"],
        "raw": raw_written,
        "sources": [str(p) for p in sess.raw_files] + [str(d) for d in sess.raw_dirs],
        "extra": sess.extra,
    }
    if previous_summary:
        meta["summary"] = previous_summary  # kept from `takeout.py summary` across re-exports
    meta_text = json.dumps(meta, indent=2, ensure_ascii=False)
    if do_redact:
        meta_text = redact(meta_text, {})
    (folder / "metadata.json").write_text(meta_text + "\n", encoding="utf-8")
    return {
        "folder": str(folder),
        "files": {
            "conversation": str(folder / "conversation-only.md"),
            "transcript": str(folder / "transcript-with-tool-logs.md"),
            "metadata": str(folder / "metadata.json"),
            "raw": str(folder / "raw") if include_raw else None,
            "summary_to_write": str(summary_path),
        },
        "summary_exists": summary_path.is_file(),
        **{k: meta[k] for k in ("agent", "session_id", "title", "cwd", "detection", "counts", "redaction")},
        "for_summary": facts,
        "summary_command": shlex.join(["python3", script, "summary", "--folder", str(folder)]),
        "refresh_command": shlex.join(
            ["python3", script, "export", "--agent", sess.agent, "--session", sess.id, "--dest", str(folder.parent)]
        ),
    }


# --------------------------------------------------------------------------- CLI


def resolve_target(args: argparse.Namespace) -> tuple[str, str, str]:
    """Return (agent, session_id, method) for list/export arguments."""
    if args.session:
        agent = args.agent or detect_agent()[0]
        return agent, args.session, "explicit-id"
    if args.title:
        agents = [args.agent] if args.agent else list(AGENTS)
        needle = args.title.lower()
        hits = [r for a in agents if adapter(a).available() for r in adapter(a).list() if needle in (r.title or "").lower()]
        if not hits:
            raise TakeoutError(f"No chat title contains {args.title!r}. Try `takeout.py list`.")
        exact = [r for r in hits if (r.title or "").lower() == needle]
        if len(exact) == 1 or len(hits) == 1:
            ref = (exact or hits)[0]
            return ref.agent, ref.id, "title-match"
        lines = "\n".join(f"  {DISPLAY[r.agent]:<12} {r.id}  {local_display(r.updated)}  {r.title}" for r in hits[:15])
        raise TakeoutError(f"{len(hits)} chats match {args.title!r}; pass --session <id>:\n{lines}")
    agent, _ = detect_agent(args.agent)
    sid, method = current_session(agent, args.marker, args.cwd)
    return agent, sid, method


def cmd_detect(args: argparse.Namespace) -> int:
    agent, how = detect_agent(args.agent)
    sid, method = current_session(agent, args.marker, args.cwd)
    print(json.dumps({"agent": agent, "agent_display": DISPLAY[agent], "agent_detected_by": how, "session_id": sid, "session_found_by": method}, indent=2))
    return 0


def cmd_list(args: argparse.Namespace) -> int:
    agents = [args.agent] if args.agent else list(AGENTS)
    refs: list[SessionRef] = []
    for name in agents:
        impl = adapter(name)
        if impl.available():
            try:
                refs.extend(impl.list())
            except (TakeoutError, sqlite3.Error, OSError) as exc:
                print(f"warning: could not list {DISPLAY[name]} chats: {exc}", file=sys.stderr)
    if args.query:
        q = args.query.lower()
        refs = [r for r in refs if q in (r.title or "").lower() or q in (r.cwd or "").lower()]
    refs.sort(key=lambda r: r.updated or "", reverse=True)
    refs = refs[: args.limit]
    if args.json:
        print(json.dumps([r.__dict__ for r in refs], indent=2, ensure_ascii=False))
        return 0
    if not refs:
        print("No chats found.")
        return 0
    for r in refs:
        print(f"{DISPLAY[r.agent]:<12} {local_display(r.updated):<17} {r.id}  {first_line(r.title or '(untitled)', 60)}")
    return 0


def cmd_marker(_: argparse.Namespace) -> int:
    print(MARKER_PREFIX + secrets.token_hex(8))
    return 0


def cmd_export(args: argparse.Namespace) -> int:
    agent, sid, method = resolve_target(args)
    sess = adapter(agent).load(sid)
    if not sess.events:
        raise TakeoutError(f"{DISPLAY[agent]} chat {sid} has no readable messages.")
    result = write_export(
        sess,
        Path(os.path.expanduser(args.dest)) if args.dest else default_dest(),
        do_redact=not args.no_redact,
        include_raw=not args.no_raw,
        max_tool_chars=args.max_tool_chars,
        method=method,
    )
    print(json.dumps(result, indent=2, ensure_ascii=False))
    return 0


def cmd_summary(args: argparse.Namespace) -> int:
    folder = Path(os.path.expanduser(args.folder)).resolve()
    meta_path = folder / "metadata.json"
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        meta = None
    if not isinstance(meta, dict) or "takeout_version" not in meta:
        raise TakeoutError(f"{folder} is not a session-takeout export folder. Pass the `folder` that `export` printed.")
    if sys.stdin is None or sys.stdin.isatty():
        raise TakeoutError("Pipe the summary Markdown in on stdin, e.g. `… summary --folder <folder> <<'EOF'` … `EOF`.")
    text = sys.stdin.read()
    if not text.strip():
        raise TakeoutError("The summary on stdin is empty; nothing was written.")
    counts: dict[str, int] = {}
    if not args.no_redact:
        text = redact(text, counts)
    path = folder / "SUMMARY.md"
    replaced = path.is_file()
    tmp = folder / ".SUMMARY.md.tmp"
    tmp.write_text(text.rstrip() + "\n", encoding="utf-8")
    os.replace(tmp, path)
    meta["summary"] = {
        "written_at": to_iso(dt.datetime.now().timestamp()),
        "redaction": {"enabled": not args.no_redact, "counts": counts},
    }
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(json.dumps({"summary": str(path), "replaced": replaced, "bytes": path.stat().st_size, **meta["summary"]}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="takeout.py", description="Export a coding-agent chat to readable files.")
    parser.add_argument("--version", action="version", version=f"session-takeout {VERSION}")
    sub = parser.add_subparsers(dest="command", required=True)

    def target_opts(p: argparse.ArgumentParser) -> None:
        p.add_argument("--agent", choices=AGENTS, help="Agent to read (default: detect the running one).")
        p.add_argument("--marker", help="Marker printed earlier by `takeout.py marker` (fallback detection).")
        p.add_argument("--cwd", help="Folder to match for the newest-chat fallback (default: current folder).")

    p_detect = sub.add_parser("detect", help="Show the running agent and current chat id.")
    target_opts(p_detect)
    p_detect.set_defaults(func=cmd_detect)

    p_list = sub.add_parser("list", help="List recent chats.")
    p_list.add_argument("--agent", choices=AGENTS)
    p_list.add_argument("--query", help="Filter by title or folder substring.")
    p_list.add_argument("--limit", type=int, default=20)
    p_list.add_argument("--json", action="store_true")
    p_list.set_defaults(func=cmd_list)

    p_marker = sub.add_parser("marker", help="Print a random marker for the fallback detection.")
    p_marker.set_defaults(func=cmd_marker)

    p_export = sub.add_parser("export", help="Export a chat (default: the current one).")
    target_opts(p_export)
    which = p_export.add_mutually_exclusive_group()
    which.add_argument("--session", help="Chat id to export (Pi also accepts a .jsonl path).")
    which.add_argument("--title", help="Export the chat whose title contains this text.")
    p_export.add_argument("--dest", help="Parent folder for the export (default: ~/Desktop/Agent Sessions).")
    p_export.add_argument("--no-redact", action="store_true", help="Keep secrets in the Markdown files.")
    p_export.add_argument("--no-raw", action="store_true", help="Skip the raw/ copy of the original files.")
    p_export.add_argument("--max-tool-chars", type=int, default=8000, help="Clip each tool call/result (0 = no limit).")
    p_export.set_defaults(func=cmd_export)

    p_summary = sub.add_parser(
        "summary",
        help="Write SUMMARY.md into an export folder from stdin (secrets redacted).",
        description="Read SUMMARY.md's Markdown from stdin and write it into an export folder, redacting secrets "
        "the same way as the export. Works where an agent's file tools cannot write outside its workspace.",
    )
    p_summary.add_argument("--folder", required=True, help="The export folder (`folder` in export's output).")
    p_summary.add_argument("--no-redact", action="store_true", help="Keep secrets in SUMMARY.md.")
    p_summary.set_defaults(func=cmd_summary)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except TakeoutError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except sqlite3.Error as exc:
        print(f"error: could not read a SQLite store ({exc}). The agent may have changed its format.", file=sys.stderr)
        return 3


if __name__ == "__main__":
    sys.exit(main())
