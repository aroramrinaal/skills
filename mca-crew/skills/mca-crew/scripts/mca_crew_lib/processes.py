"""Process identity and process-group stops, so cancellation never signals a reused PID."""

from __future__ import annotations

import os
import signal
import subprocess
import time

from .errors import Fail


def process_table():
    """Read process identities without command lines or environment values."""
    proc = subprocess.run(["ps", "-axo", "pid=,pgid=,stat=,lstart="],
                          capture_output=True, text=True, timeout=10,
                          env={**os.environ, "LC_ALL": "C", "TZ": "UTC"})
    if proc.returncode:
        raise Fail("could not inspect processes; execution state is unconfirmed", 1, "error")
    rows = {}
    for line in proc.stdout.splitlines():
        fields = line.split(None, 3)
        if len(fields) == 4 and "Z" not in fields[2]:
            rows[int(fields[0])] = {"pid": int(fields[0]), "pgid": int(fields[1]),
                                    "started": " ".join(fields[3].split())}
    return rows


def process_identity(pid):
    return process_table().get(pid)


def same_process(identity, table=None):
    if not identity:
        return False
    actual = (process_table() if table is None else table).get(identity["pid"])
    return actual is not None and actual["started"] == identity["started"]


def group_members(pgid):
    return {pid: row for pid, row in process_table().items() if row["pgid"] == pgid}


def stop_group(identity, proc=None, owned=False):
    """Stop the entire group, even after its leader exits.

    SIGTERM goes first: mca then writes out the session (with --keep-incomplete, the work so far),
    unlocks it and prints its result, so the run can be resumed. During recovery, refuse to signal
    a reused PID or an unidentifiable orphan group; such runs keep their reservation.
    """
    if not identity:
        return False
    pgid = identity["pid"]
    members = group_members(pgid)
    if not members:
        return True
    leader = process_table().get(pgid)
    if leader and not same_process(identity, {pgid: leader}):
        return False
    if not leader and not owned:
        return False
    for sig, grace in ((signal.SIGTERM, 8), (signal.SIGINT, 3), (signal.SIGKILL, 2)):
        try:
            os.killpg(pgid, sig)
        except ProcessLookupError:
            return True
        except PermissionError:
            return False
        deadline = time.monotonic() + grace
        while time.monotonic() < deadline:
            if proc is not None:
                proc.poll()  # reap the leader; zombies cannot do any more work
            if not group_members(pgid):
                return True
            time.sleep(0.1)
    return not group_members(pgid)
