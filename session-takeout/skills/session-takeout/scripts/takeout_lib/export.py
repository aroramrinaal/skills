"""Writing an export folder: Markdown files, raw/ copy, and metadata.json."""

from __future__ import annotations

import contextlib
import datetime as dt
import json
import re
import shlex
import shutil
from pathlib import Path

from .constants import DISPLAY, VERSION
from .model import Session
from .util import home, local_display, to_iso
from .redaction import redact, redact_strings
from .rendering import render_conversation, render_transcript
from .facts import summary_facts

# The command agents run (`summary_command`, `refresh_command`): the takeout.py entry point next to
# this package, resolved the same way the single-file script resolved its own path.
ENTRY_SCRIPT = Path(__file__).resolve().parent.parent / "takeout.py"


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
    # The folder's date is the chat's last activity in this machine's time zone, matching the local
    # dates in the Markdown headers and SUMMARY.md (not UTC, which is a day off around midnight).
    date = local_display(sess.updated or sess.created or to_iso(dt.datetime.now().timestamp()))[:10]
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
    script = str(ENTRY_SCRIPT)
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
