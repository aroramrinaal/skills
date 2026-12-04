"""Command-line interface: argument parsing and the detect/list/marker/export/summary commands."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import secrets
import sqlite3
import sys
from pathlib import Path

from .constants import AGENTS, DISPLAY, MARKER_PREFIX, VERSION
from .errors import TakeoutError
from .model import SessionRef
from .util import first_line, local_display, to_iso
from .agents import adapter
from .detection import current_session, detect_agent
from .redaction import redact
from .export import default_dest, write_export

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
