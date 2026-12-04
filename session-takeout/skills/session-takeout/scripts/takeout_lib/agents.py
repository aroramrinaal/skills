"""Registry of agent adapters.

To support a new agent:
  1. Add `agent_<name>.py` with an `Adapter` subclass (see agent_base.py).
  2. Register it in ADAPTERS below.
  3. Add its rows to AGENTS, DISPLAY, SESSION_ENV and PRESENCE_ENV in constants.py.
  4. Teach detection.agent_from_process its process name, if it has one.
  5. Add references/<name>.md describing its storage format."""

from __future__ import annotations

from .constants import AGENTS
from .errors import TakeoutError
from .agent_base import Adapter
from .agent_claude_code import ClaudeCode
from .agent_codex import Codex
from .agent_opencode import OpenCode
from .agent_antigravity import Antigravity
from .agent_pi import Pi
from .agent_mca import Mca

ADAPTERS: dict[str, type[Adapter]] = {
    "claude-code": ClaudeCode,
    "codex": Codex,
    "opencode": OpenCode,
    "antigravity": Antigravity,
    "pi": Pi,
    "mca": Mca,
}


def adapter(agent: str) -> Adapter:
    if agent not in ADAPTERS:
        raise TakeoutError(f"Unknown agent {agent!r}; choose one of: {', '.join(AGENTS)}")
    return ADAPTERS[agent]()
