"""Run records on disk under ~/.mca-crew/runs, with a lock for read-modify-write."""

from __future__ import annotations

import fcntl
import json
import os
import tempfile
from contextlib import contextmanager
from pathlib import Path

from .constants import ACTIVE, RUN_ID_RE, SES_ID_RE
from .errors import Fail
from .util import crew_home, now, runs_dir
from .gitops import git_root


@contextmanager
def state_lock():
    """Serialize short state transactions across CLI processes (macOS/Linux)."""
    crew_home().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(crew_home() / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def record_path(run_id):
    return runs_dir() / run_id / "run.json"


def save(record):
    """Atomic replacement. Callers serialize read/modify/write with state_lock."""
    path = record_path(record["run_id"])
    fd, temporary = tempfile.mkstemp(prefix="run-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            json.dump(record, stream, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        Path(temporary).unlink(missing_ok=True)


def load(run_id):
    return json.loads(record_path(run_id).read_text())


def all_records():
    """Every saved record, newest first."""
    records = []
    for path in runs_dir().glob("*/run.json"):
        try:
            records.append(json.loads(path.read_text()))
        except (OSError, ValueError):
            continue
    return sorted(records, key=lambda record: record["created_at"], reverse=True)


def find_run(ref):
    """Look a run up by run id, or by mca session id (newest run of that session)."""
    if RUN_ID_RE.fullmatch(ref) and record_path(ref).is_file():
        return load(ref)
    if SES_ID_RE.fullmatch(ref):
        for record in all_records():
            if record["mca"].get("session_id") == ref:
                return record
    return None


def require_run(ref):
    record = find_run(ref)
    if not record:
        raise Fail(f"no run found for {ref!r}")
    return record


def finish(record, status, error):
    record.update(status=status, error=error,
                  finished_at=None if status in ACTIVE else now(), recovery_owner=None)
    with state_lock():
        current = load(record["run_id"])
        # A late writer must not resurrect or overwrite a terminal record.
        if current["status"] not in ACTIVE:
            return current
        save(record)
    return record


def assert_available(mode, cwd, session_id):
    """Run under state_lock so checking ownership and reserving it are atomic."""
    workspace = git_root(cwd) or cwd.resolve()
    for active in all_records():
        if active["status"] not in ACTIVE:
            continue
        source_session = (active["request"].get("resume_from") or {}).get("session_id")
        same_session = session_id and session_id in (active["mca"].get("session_id"), source_session)
        active_workspace = (Path(active["workspace"]) if active.get("workspace") else
                            git_root(active["cwd"]) or Path(active["cwd"]).resolve())
        same_folder = active_workspace == workspace
        if same_session or (same_folder and "implement" in (mode, active["mode"])):
            raise Fail(f"run {active['run_id']} owns this session or worktree; inspect status or cancel it before continuing")
