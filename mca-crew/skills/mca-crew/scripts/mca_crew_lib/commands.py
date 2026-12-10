"""`status`, `list`, `verify`, `cancel` and the background worker entry."""

from __future__ import annotations

import os
import signal
import time
from pathlib import Path

from .constants import ACTIVE
from .errors import Fail
from .util import emit, now
from .hosts import detect_host
from .processes import same_process
from .records import all_records, assert_available, load, require_run, save, state_lock
from .execution import execute, refresh, wait_for
from .digest import show


def cmd_worker(args):
    record = execute(require_run(args.run_id))
    return 0 if record["status"] == "completed" else 1


def cmd_status(args):
    records = wait_for([require_run(run) for run in args.runs], args.wait)
    return show(records if len(records) > 1 else records[0], args)


def cmd_list(args):
    host = detect_host(args.host)
    chat = host["session_id"] if args.current else None
    if args.current and not chat:
        raise Fail("no chat id was found for the calling agent, so there's nothing to filter by; "
                   "pass --host as you did to `run`, or set MCA_CREW_HOST and MCA_CREW_HOST_SESSION")
    rows = []
    for record in all_records():
        if args.current and (record.get("host") or {}).get("session_id") != chat:
            continue
        record = refresh(record)
        rows.append({
            "run_id": record["run_id"],
            "created_at": record["created_at"],
            "host": (record.get("host") or {}).get("agent"),
            "name": record.get("name"),
            "mode": record["mode"],
            "status": record["status"],
            "cwd": record["cwd"],
            "session_id": record["mca"]["session_id"],
            "model": record["mca"].get("model") or (record.get("target") or {}).get("id"),
            "cost": record["mca"].get("cost"),
            "claimed": (record["claimed"] or {}).get("status"),
            "verdict": record["verification"]["verdict"],
        })
        if len(rows) >= args.limit:
            break
    return emit(rows)


def cmd_verify(args):
    record = refresh(require_run(args.run))
    if record["status"] in ACTIVE:
        raise Fail("the run is still in progress")
    checks = []
    for item in args.check:
        result, sep, command = item.partition("=")
        if not sep or result not in ("passed", "failed") or not command.strip():
            raise Fail(f"--check {item!r} should look like 'passed=npm test' or 'failed=npm test'")
        checks.append({"command": command.strip(), "status": result})
    with state_lock():
        record = load(record["run_id"])
        if record["status"] in ACTIVE:
            raise Fail("the run is still in progress")
        assert_available(record["mode"], Path(record["cwd"]), record["mca"]["session_id"])
        record["verification"] = {"verdict": args.verdict, "checks": checks, "notes": args.note, "at": now()}
        save(record)
    return show(record, args)


def cmd_cancel(args):
    record = refresh(require_run(args.run))
    if record["status"] not in ACTIVE:
        return show(record, args)
    if same_process(record.get("worker")):
        try:
            os.kill(record["worker"]["pid"], signal.SIGTERM)
        except ProcessLookupError:
            pass
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        record = refresh(record)
        if record["status"] not in ACTIVE or record["status"] == "orphaned":
            break
        time.sleep(1)
    return show(record, args, 1 if record["status"] in ACTIVE else 0)
