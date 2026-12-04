"""Which agent is running this command, and which of its chats is the current one."""

from __future__ import annotations

import os
import re
import subprocess
from pathlib import Path

from .constants import AGENTS, DISPLAY, PRESENCE_ENV, SESSION_ENV
from .errors import TakeoutError
from .agents import adapter

def _process_chain(limit: int = 30) -> list[tuple[str, str]]:
    """(comm, args) for this process's ancestors, nearest first. Empty if `ps` is unavailable."""
    chain: list[tuple[str, str]] = []
    pid = os.getppid()
    for _ in range(limit):
        if pid <= 1:
            break
        try:
            out = subprocess.run(
                ["ps", "-o", "ppid=", "-o", "comm=", "-p", str(pid)], capture_output=True, text=True, check=False, timeout=5
            ).stdout.strip()
            args = subprocess.run(
                ["ps", "-o", "args=", "-p", str(pid)], capture_output=True, text=True, check=False, timeout=5
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            break
        if not out:
            break
        ppid_text, _, comm = out.partition(" ")
        chain.append((comm.strip(), args))
        try:
            pid = int(ppid_text)
        except ValueError:
            break
    return chain


def agent_from_process(comm: str, args: str) -> str | None:
    base = os.path.basename(comm).lower()
    if base == "claude" or base.startswith("claude-code"):
        return "claude-code"
    if base.startswith("codex"):
        return "codex"
    if base.startswith("opencode"):
        return "opencode"
    if base.startswith("language_server") or base == "antigravity" or "antigravity.app" in comm.lower():
        return "antigravity"
    if base == "mca" or re.search(r"(?:^|[/\s])mca(?:\s|$)|minimal-coding-agent/dist/cli\.js", args):
        return "mca"
    if base == "pi" or re.search(r"(?:^|[/\s])pi(?:\s|$)|pi-coding-agent|@earendil-works/pi", args):
        return "pi"
    return None


def _tail(path: Path, size: int = 262_144) -> bytes:
    try:
        with path.open("rb") as fh:
            fh.seek(max(0, path.stat().st_size - size))
            return fh.read()
    except OSError:
        return b""


def _innermost_by_activity(agents: list[str]) -> str | None:
    """Nested agents (e.g. Codex started from a Claude Code terminal) leave several session vars set,
    and sandboxes may block `ps`. The agent running this command logged the command moments ago, while
    the outer agent is blocked waiting on it, so pick the chat log that mentions takeout and was
    written last."""
    scored: list[tuple[float, str]] = []
    for agent in agents:
        impl = adapter(agent)
        value = next((os.environ[v] for v in SESSION_ENV[agent] if os.environ.get(v)), "")
        path = impl.session_file(impl.resolve_env_id(value)) if value else None
        if path is None or not path.is_file():
            continue
        candidates = [path] + [path.with_name(path.name + s) for s in ("-wal",) if path.with_name(path.name + s).is_file()]
        if not any(b"takeout" in _tail(p) for p in candidates):
            continue
        scored.append((max(p.stat().st_mtime for p in candidates), agent))
    if not scored:
        return None
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.5:
        return None  # too close to call
    return scored[0][1]


def detect_agent(explicit: str | None = None) -> tuple[str, str]:
    if explicit:
        return explicit, "flag"
    for comm, args in _process_chain():
        found = agent_from_process(comm, args)
        if found:
            return found, "process"
    with_ids = [a for a in AGENTS if any(os.environ.get(v) for v in SESSION_ENV[a])]
    if len(with_ids) == 1:
        return with_ids[0], "env"
    if len(with_ids) > 1:
        picked = _innermost_by_activity(with_ids)
        if picked:
            return picked, "env-newest-log"
        raise TakeoutError(
            "Several agents' session variables are set (" + ", ".join(with_ids) + "), probably nested agents. "
            "Re-run with --agent <name>."
        )
    present = [a for a in AGENTS if any(os.environ.get(v) for v in PRESENCE_ENV[a])]
    if len(present) == 1:
        return present[0], "env"
    raise TakeoutError("Could not tell which coding agent is running. Re-run with --agent " + "|".join(AGENTS) + ".")


def current_session(agent: str, marker: str | None = None, cwd: str | None = None) -> tuple[str, str]:
    """Return (session_id, method). Order: env var, marker, newest chat for this folder."""
    impl = adapter(agent)
    for var in SESSION_ENV[agent]:
        value = os.environ.get(var)
        if value:
            return impl.resolve_env_id(value), f"env:{var}"
    if marker:
        found = impl.find_marker(marker)
        if found:
            return found, "marker"
    found = impl.newest_for_cwd(cwd or os.getcwd())
    if found:
        return found, "newest-in-folder"
    raise TakeoutError(
        f"Could not find the current {DISPLAY[agent]} chat. Run `takeout.py list --agent {agent}` and pass --session <id>."
    )
