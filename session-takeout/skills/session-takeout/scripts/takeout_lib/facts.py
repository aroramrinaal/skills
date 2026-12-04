"""Facts for SUMMARY.md that the agent cannot recall itself: links, changed files, dates."""

from __future__ import annotations

import contextlib
import json
import os
import re
from typing import Any

from .constants import DISPLAY
from .model import Session
from .util import local_display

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
