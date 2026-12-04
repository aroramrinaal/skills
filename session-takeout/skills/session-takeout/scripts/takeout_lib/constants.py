"""Fixed facts about the supported agents: names, display names, and the env vars they set."""

from __future__ import annotations

VERSION = "0.2.1"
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
