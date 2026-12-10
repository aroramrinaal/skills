#!/usr/bin/env python3
"""mca-crew relay: run one bounded task in a local headless mca session for another coding agent.

The calling agent (Claude Code, Codex, Antigravity, Gemini CLI, OpenCode, Cursor, Pi, mca itself
or any other Agent Skills harness) runs this script instead of building `mca run` commands by
hand. It checks the request against what the installed mca offers (`mca info --json`), sets the
permission boundary for the chosen mode, creates the git worktree for implement runs, captures
mca's JSON result, and writes a run record that keeps mca's claims apart from what git shows and
from the calling agent's own verification.

  relay.py preflight                     check mca, its headless features and provider keys (no model call)
  relay.py models [--ready-only]         list providers, model aliases and their effort levels
  relay.py run --mode review ...         start a run (see `relay.py run --help`)
  relay.py status RUN [--wait SECONDS]   print a run record
  relay.py messages RUN_OR_SESSION [N]   list a worker chat's messages, or print those picked by number
  relay.py list [--limit N] [--current]  list recent runs
  relay.py verify RUN --verdict V ...    record the calling agent's own verification
  relay.py cancel RUN                    stop a running run

Environment: MCA_CREW_HOME (state folder, default ~/.mca-crew), MCA_CREW_BIN (path to the mca
executable, default: found on PATH), MCA_CREW_CONFIG (an mca deployment config for every run),
MCA_CREW_DATA_DIR (MCA_DATA_DIR for worker sessions, default: the user's own), MCA_CREW_HOST /
MCA_CREW_HOST_SESSION (name the calling agent and its chat when it is not detected), and
MCA_CREW_MAX_DEPTH (how many mca-crew hops may nest, default 1).

Standard library only, Python 3.10+, macOS and Linux. This file is the entry point; the code
lives in the `mca_crew_lib` package next to it (see mca_crew_lib/__init__.py for the module map).
"""

from __future__ import annotations

import os
import sys

# Leave installed skill folders (plugin caches, ~/.agents/skills) exactly as installed.
sys.dont_write_bytecode = True

# Python puts this script's folder on sys.path, except under -I / -P / PYTHONSAFEPATH and when the
# file is loaded by path. Add it so `mca_crew_lib` is always importable.
_HERE = os.path.dirname(os.path.realpath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

from mca_crew_lib.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
