"""mca (minimal-coding-agent) adapter: session JSONL plus task patches. Format notes: references/mca.md."""

from __future__ import annotations

import contextlib
import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from .errors import TakeoutError
from .model import Event, Session, SessionRef
from .util import as_text, file_contains, home, mtime_iso, newest_first, pretty_json_string, prompt_title, read_jsonl, to_iso
from .agent_base import Adapter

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
