"""Which calling agent (host) runs the relay, from the variables its shell tool sets or from --host."""

from __future__ import annotations

import os

from .constants import HOST_RE
from .errors import Fail


# Calling agents ("hosts"), recognised by the variables their shell tools set:
# (id, display name, chat-id variables, presence-only variables). Only the record, the session's title
# and labels, the worker's system prompt and `list --current` use this, so an unknown host still works.
# An agent started from another one inherits its variables, so several can match; then --host decides.
# Without it the first match wins, and Claude Code comes last because others are often started from it.
HOSTS = (
    ("codex", "Codex", ("CODEX_THREAD_ID", "CODEX_SESSION_ID"), ()),
    ("antigravity", "Antigravity", ("ANTIGRAVITY_CONVERSATION_ID",), ("ANTIGRAVITY_PROJECT_ID",)),
    ("mca", "mca", ("MCA_SESSION_ID", "MCA_SESSION_FILE"), ()),
    ("opencode", "OpenCode", ("OPENCODE_SESSION_ID",), ("OPENCODE",)),
    ("pi", "Pi", ("PI_SESSION_ID", "PI_SESSION_FILE"), ()),
    ("gemini-cli", "Gemini CLI", (), ("GEMINI_CLI",)),
    ("cursor", "Cursor", ("CURSOR_SESSION_ID",), ("CURSOR_AGENT",)),
    ("claude-code", "Claude Code", ("CLAUDE_CODE_SESSION_ID",), ("CLAUDECODE",)),
)

# Set in every Cursor terminal, whichever agent runs there: used only when nothing else names the agent.
CURSOR_HINT = "CURSOR_TRACE_ID"


def _env(name):
    return (os.environ.get(name) or "").strip()[:300]


def _host(agent, detection, session=""):
    """A host entry; the chat id comes from the agent's own variables unless given."""
    _, name, id_vars, _ = next((entry for entry in HOSTS if entry[0] == agent), (agent, agent, (), ()))
    session = session or next((_env(var) for var in id_vars if _env(var)), "")
    return {"agent": agent, "name": name, "session_id": session or None, "detection": detection}


def clean_host(value):
    """A --host value as an id, or None when the flag wasn't given."""
    if value is None:
        return None
    agent = value.strip().lower()
    if not HOST_RE.fullmatch(agent):
        raise Fail(f"--host {value!r} isn't an agent id; use lowercase letters, digits, '.', '_' or '-', "
                   "e.g. claude-code or codex")
    return agent


def detect_host(asked=None):
    """The calling agent and its chat id: MCA_CREW_HOST, else the one agent whose variables are set, else --host."""
    asked = clean_host(asked)
    explicit = _env("MCA_CREW_HOST").lower()
    if HOST_RE.fullmatch(explicit):
        return _host(explicit, "env:MCA_CREW_HOST", _env("MCA_CREW_HOST_SESSION"))
    matches = []
    for agent, _, id_vars, presence_vars in HOSTS:
        found = next((var for var in id_vars + presence_vars if _env(var)), None)
        if found:
            matches.append(_host(agent, f"env:{found}"))
    if asked and len(matches) != 1:
        host = _host(asked, "flag:--host")
    elif matches:
        host = matches[0]
    elif _env(CURSOR_HINT):
        host = _host("cursor", f"env:{CURSOR_HINT}")
    else:
        return {"agent": None, "name": None, "session_id": None, "detection": None}
    others = [match["agent"] for match in matches if match["agent"] != host["agent"]]
    if others:
        host["also_detected"] = others
    return host


def host_notes(host, asked=None):
    """What the caller should know about how its agent was recorded."""
    asked, detection = clean_host(asked), host["detection"]
    if detection in ("flag:--host", "env:MCA_CREW_HOST"):
        return []
    if asked and asked != host["agent"]:
        return [f"--host {asked} was ignored: the environment shows {host['agent']} ({detection}), so the host was "
                "recorded as that. Set MCA_CREW_HOST to override it."]
    if host.get("also_detected"):
        return [f"Variables from several agents are set ({', '.join([host['agent'], *host['also_detected']])}); "
                f"recorded the host as {host['agent']}. Pass --host, or set MCA_CREW_HOST, to name the calling agent."]
    return []
