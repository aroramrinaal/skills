"""Fixed values: paths, schemas, required mca features, the default request, ids and patterns."""

from __future__ import annotations

import re
import signal
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parents[2]
# The entry point every subprocess (background worker, gated exec) is started with.
RELAY_SCRIPT = SKILL_DIR / "scripts" / "relay.py"
RECORD_SCHEMA = "mca-crew.run/v1"
INFO_SCHEMA = 1
HEADLESS_SCHEMA = 1
MESSAGES_SCHEMA = 1  # `mca sessions messages --json`

# Every run relies on these; a missing one means the installed mca is too old. No weaker fallback.
REQUIRED_FEATURES = ("bare", "bash-allow", "bash-deny", "include-patch", "json", "json-schema",
                     "keep-incomplete", "plan-bash", "scrub-env", "session-id", "title")

# Modes that run read-only in mca's Plan mode, in the caller's folder, under the read-only tripwire.
READ_ONLY_MODES = ("scout", "review")
MODES = (*READ_ONLY_MODES, "implement")

VERDICTS = ("confirmed", "partial", "rejected")
ACTIVE = ("queued", "running", "stopping", "orphaned")
STOP_SIGNALS = (signal.SIGTERM, signal.SIGINT, signal.SIGHUP)

# A limit (turns, tool calls, cost, time) that ends a run with exit 0 still made mca's last request
# answer with structured_output, so the report is usable; the record says which limit ended it.
BUDGET_STOPS = ("max_turns", "max_tool_calls", "max_cost", "max_duration")

# A fork onto another model is refused when the session's context is larger than this: none of it is
# cached for the new model. Counted in tokens because the relay doesn't know prices.
LARGE_FORK_TOKENS = 50_000

# Without --compact-at a run compacts at the lower of these: a share of a 1M-token window alone would let
# a chat grow to hundreds of thousands of tokens, all resent on every request.
AUTO_COMPACT_TOKENS = 120_000
AUTO_COMPACT_PERCENT = 75

# compact_at None is worked out once the model is known (request.auto_compact_at); compact_at_auto says
# that the value came from there and not from --compact-at, and is carried along with it on resume.
DEFAULT_REQUEST = {
    "provider": None, "model": None, "effort": None, "fallback_model": None, "openrouter_provider": None,
    "config": None, "max_turns": 40, "max_tool_calls": 80, "max_cost": None, "max_duration_s": None,
    "timeout_s": 1800, "bash_timeout_s": 60, "bash_timeout_max_s": 300, "compact_at": None, "compact_at_auto": True,
    "allow": [], "deny": [], "add_dirs": [], "deny_read": [], "write_scopes": [], "sandbox": False, "scrub_env": True, "web": False,
}

NAME_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,47}")
RUN_ID_RE = re.compile(r"\d{8}-\d{6}-[0-9a-f]{4}")
SES_ID_RE = re.compile(r"ses_[0-9a-f]{12}[A-Za-z0-9]{14}")
MODEL_RE = re.compile(r"[A-Za-z0-9._:@/\[\]+-]{1,160}")
PROVIDER_RE = re.compile(r"[A-Za-z0-9._-]{1,64}")
EFFORT_RE = re.compile(r"[a-z]{1,16}")
HOST_RE = re.compile(r"[a-z0-9][a-z0-9._-]{0,47}")
# mca reads a bare number as a percentage of the window (1-95); a token count needs k or m.
COMPACT_RE = re.compile(r"off|(?:[1-9]|[1-8][0-9]|9[0-5])%?|[1-9][0-9]*(?:\.[0-9]+)?[kKmM]")
DURATION_RE = re.compile(r"([1-9][0-9]*)([smh]?)")
