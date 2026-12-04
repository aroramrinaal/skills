"""Markdown rendering: conversation-only.md and transcript-with-tool-logs.md."""

from __future__ import annotations

import re

from .constants import DISPLAY
from .model import Event, Session
from .util import first_line, local_display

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
