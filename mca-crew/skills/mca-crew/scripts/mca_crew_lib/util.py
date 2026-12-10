"""Small helpers: timestamps, JSON output, the state folder and the nesting depth."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _without_baseline(payload):
    # The read-only baseline hashes every file in the repo; it stays in run.json, out of the
    # agent's context, where a large repository would turn every status poll into pages of hashes.
    if isinstance(payload, dict):
        return {key: value for key, value in payload.items() if key != "baseline"}
    return payload


def emit(payload, code=0):
    payload = [_without_baseline(p) for p in payload] if isinstance(payload, list) else _without_baseline(payload)
    print(json.dumps(payload, indent=1, ensure_ascii=False))
    return code


def crew_home():
    return Path(os.environ.get("MCA_CREW_HOME") or Path.home() / ".mca-crew").expanduser().resolve()


def runs_dir():
    return crew_home() / "runs"


def data_dir_environment(environ):
    """MCA_DATA_DIR for mca calls that touch worker sessions, when MCA_CREW_DATA_DIR moves them."""
    data_dir = environ.get("MCA_CREW_DATA_DIR")
    return {"MCA_DATA_DIR": str(Path(data_dir).expanduser())} if data_dir else {}


def int_env(name, default):
    try:
        return int((os.environ.get(name) or "").strip() or default)
    except ValueError:
        return default


def depth_state():
    return int_env("MCA_CREW_DEPTH", 0), int_env("MCA_CREW_MAX_DEPTH", 1)
