"""Agent-neutral data model every adapter produces: events, chat references, and whole chats."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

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
