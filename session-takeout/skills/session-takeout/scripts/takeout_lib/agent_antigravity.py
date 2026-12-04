"""Antigravity adapter: protobuf conversation files. Format notes: references/antigravity.md."""

from __future__ import annotations

import contextlib
import json
import os
import sqlite3
from pathlib import Path

from .errors import TakeoutError
from .model import Event, Session, SessionRef
from .util import home, mtime_iso, newest_first, pretty_json_string, prompt_title, sqlite_snapshot, to_iso
from .protobuf import pb_fields, pb_str, pb_timestamp
from .agent_base import Adapter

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
