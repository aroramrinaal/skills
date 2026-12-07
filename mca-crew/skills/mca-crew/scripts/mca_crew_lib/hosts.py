"""Which calling agent (host) runs the relay, from the variables its shell tool sets."""

from __future__ import annotations

import os

from .constants import HOST_RE


# Calling agents ("hosts"), recognised by the variables their shell tools set:
# (id, display name, chat-id variables, presence-only variables). Only the record, the worker's
# system prompt and `list --current` use this, so an unknown host still works. Claude Code comes
# last because other agents are often started from its terminal and inherit its variables.
HOSTS = (
    ("codex", "Codex", ("CODEX_THREAD_ID", "CODEX_SESSION_ID"), ()),
    ("antigravity", "Antigravity", ("ANTIGRAVITY_CONVERSATION_ID",), ("ANTIGRAVITY_PROJECT_ID",)),
    ("mca", "mca", ("MCA_SESSION_ID", "MCA_SESSION_FILE"), ()),
    ("opencode", "OpenCode", ("OPENCODE_SESSION_ID",), ("OPENCODE",)),
    ("pi", "Pi", ("PI_SESSION_ID", "PI_SESSION_FILE"), ()),
    ("cursor", "Cursor", ("CURSOR_SESSION_ID",), ("CURSOR_TRACE_ID",)),
    ("claude-code", "Claude Code", ("CLAUDE_CODE_SESSION_ID",), ("CLAUDECODE",)),
)


def detect_host():
    """The calling agent and its chat id, from MCA_CREW_HOST or its shell tool's variables."""
    def env(name):
        return (os.environ.get(name) or "").strip()[:300]

    explicit = env("MCA_CREW_HOST").lower()
    if HOST_RE.fullmatch(explicit):
        known = next((entry for entry in HOSTS if entry[0] == explicit), None)
        session = env("MCA_CREW_HOST_SESSION") or next(
            (env(var) for var in (known[2] if known else ()) if env(var)), "")
        return {"agent": explicit, "name": known[1] if known else explicit,
                "session_id": session or None, "detection": "env:MCA_CREW_HOST"}
    matches = []
    for agent, name, id_vars, presence_vars in HOSTS:
        found = next((var for var in id_vars + presence_vars if env(var)), None)
        if found:
            session = next((env(var) for var in id_vars if env(var)), "")
            matches.append({"agent": agent, "name": name, "session_id": session or None,
                            "detection": f"env:{found}"})
    if not matches:
        return {"agent": None, "name": None, "session_id": None, "detection": None}
    host = matches[0]
    if len(matches) > 1:
        # Nested agents leave several sets of variables; MCA_CREW_HOST settles it.
        host["also_detected"] = [match["agent"] for match in matches[1:]]
    return host
