"""OpenCode adapter: its SQLite store, read from a snapshot. Format notes: references/opencode.md."""

from __future__ import annotations

import contextlib
import json
import os
from pathlib import Path

from .errors import TakeoutError
from .model import Event, Session, SessionRef
from .util import as_text, home, newest_first, sqlite_snapshot, to_iso
from .agent_base import Adapter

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
