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

This file is the entry point; the code lives in the `takeout_lib` package next to it
(see takeout_lib/__init__.py for the module map).
"""

from __future__ import annotations

import os
import sys

if __name__ == "__main__":
    # Leave installed skill folders (plugin caches, ~/.agents/skills) exactly as installed.
    sys.dont_write_bytecode = True

# Python puts this script's folder on sys.path, except under -I / -P / PYTHONSAFEPATH and when the
# file is loaded by path (as the tests do). Add it so `takeout_lib` is always importable.
_HERE = os.path.dirname(os.path.realpath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

# Re-exported so `import takeout` (tests, other callers) keeps the single-file module's names.
from takeout_lib.agent_base import Adapter  # noqa: E402,F401
from takeout_lib.agents import ADAPTERS, adapter  # noqa: E402,F401
from takeout_lib.cli import build_parser, main  # noqa: E402,F401
from takeout_lib.constants import AGENTS, DISPLAY, MARKER_PREFIX, PRESENCE_ENV, SESSION_ENV, VERSION  # noqa: E402,F401
from takeout_lib.detection import _innermost_by_activity, agent_from_process, current_session, detect_agent  # noqa: E402,F401
from takeout_lib.errors import TakeoutError  # noqa: E402,F401
from takeout_lib.export import default_dest, safe_name, write_export  # noqa: E402,F401
from takeout_lib.facts import collect_changed_files, collect_links, summary_facts  # noqa: E402,F401
from takeout_lib.model import Event, Session, SessionRef  # noqa: E402,F401
from takeout_lib.protobuf import pb_get, pb_str, pb_timestamp  # noqa: E402,F401
from takeout_lib.redaction import redact, redact_strings  # noqa: E402,F401
from takeout_lib.rendering import demote_headings, fence, render_conversation, render_transcript  # noqa: E402,F401
from takeout_lib.util import local_display, prompt_title, to_iso  # noqa: E402,F401

if __name__ == "__main__":
    sys.exit(main())
