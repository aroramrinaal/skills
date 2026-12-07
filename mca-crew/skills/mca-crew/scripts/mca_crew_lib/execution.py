"""Run mca for a reserved record through the gated launch, and recover lost workers."""

from __future__ import annotations

import json
import os
import signal
import time
import subprocess
import sys
from pathlib import Path

from .constants import ACTIVE, READ_ONLY_MODES, RELAY_SCRIPT, STOP_SIGNALS
from .errors import Fail, Interrupted
from .util import now
from .discovery import mca_bin, require_info
from .command import mca_args, worker_environment
from .gitops import fingerprint, git_root
from .processes import process_identity, process_table, same_process, stop_group
from .records import finish, load, require_run, save, state_lock
from .results import observe, read_result


def wait_for(records, seconds):
    """Refresh records until none is active or `seconds` pass. Returns the refreshed records."""
    deadline = time.monotonic() + max(seconds or 0, 0)
    while True:
        records = [refresh(record) for record in records]
        if all(r["status"] not in ACTIVE or r["status"] == "orphaned" for r in records) or time.monotonic() >= deadline:
            return records
        time.sleep(2)


def refresh(record):
    """Reconcile lost workers; never release a live or unconfirmed execution."""
    with state_lock():
        record = load(record["run_id"])
        if record["status"] not in ACTIVE:
            return record
        table = process_table()
        if same_process(record.get("worker"), table):
            return record
        if record["status"] == "queued" and same_process(record.get("launcher"), table):
            return record
        if same_process(record.get("recovery_owner"), table):
            return record
        record.update(status="stopping", recovery_owner=process_identity(os.getpid()))
        save(record)
    child = record.get("child")
    # With the gated launch protocol an unrecorded child cannot start mca.
    stopped = stop_group(child) if child else record.get("gated_launch", False)
    if stopped:
        baseline = record.get("baseline") or {}
        observe(record, Path(record["git_root"]) if record.get("git_root") else None, baseline)
        return finish(record, "error", "the relay worker was lost; execution has stopped")
    return finish(record, "orphaned", "worker lost; execution could not be confirmed stopped; inspect the recorded process group")


def _interrupt(signum, frame):
    for sig in STOP_SIGNALS:
        signal.signal(sig, signal.SIG_IGN)
    raise Interrupted()


def execute(record):
    """Own a queued reservation, run mca, and retain it until its group stops."""
    with state_lock():
        record = load(record["run_id"])
        if record["status"] != "queued":
            return record
        if record.get("worker") and record["worker"]["pid"] != os.getpid():
            raise Fail("this run already belongs to another worker")
        record.update(worker_pid=os.getpid(), worker=process_identity(os.getpid()))
        if record["worker"] is None:
            raise Fail("could not establish worker process identity", 1, "error")
        save(record)  # before probing the CLI or reading the repository

    files = record["files"]
    proc, child = None, None
    root, before = None, None
    status, error = "completed", None
    handlers = {sig: signal.signal(sig, _interrupt) for sig in STOP_SIGNALS}
    try:
        binary = mca_bin()
        if not binary:
            raise Fail("mca not found; install Minimal Coding Agent or set MCA_CREW_BIN", 127, "mca_unavailable")
        info = require_info(binary, record["request"]["config"])
        record["mca"]["version"] = info.get("version")
        argv = [binary, *mca_args(record, info, files)]
        Path(files["run_dir"], "command.json").write_text(json.dumps(argv, indent=2))
        if record["mode"] in READ_ONLY_MODES:
            root = git_root(record["cwd"])
            try:
                before = fingerprint(root) if root else None
            except Fail as exc:
                record["notes"].append(f"Read-only snapshot unavailable: {exc}")
            if before is None:
                record["notes"].append("Read-only tripwire coverage is unavailable; inspect files independently.")
        record.update(status="running", started_at=now(), baseline=before,
                      git_root=str(root) if root else None)
        with state_lock():
            save(record)
        with open(files["stdout"], "wb") as out, open(files["stderr"], "wb") as err:
            # The wrapper cannot exec mca until we save its process identity
            # and release its stdin gate. A SIGKILL before that closes the pipe.
            mask = signal.pthread_sigmask(signal.SIG_BLOCK, STOP_SIGNALS)
            try:
                proc = subprocess.Popen(
                    [sys.executable, str(RELAY_SCRIPT), "_exec", record["run_id"]],
                    cwd=record["cwd"], stdin=subprocess.PIPE, stdout=out, stderr=err,
                    start_new_session=True,
                )
                child = process_identity(proc.pid)
                if not child:
                    raise Fail("could not identify the gated mca process", 1, "error")
                record["child"] = child
                with state_lock():
                    save(record)
            finally:
                signal.pthread_sigmask(signal.SIG_SETMASK, mask)
            try:
                proc.communicate(b"G" + Path(files["brief"]).read_bytes(), timeout=record["request"]["timeout_s"])
            except subprocess.TimeoutExpired:
                status, error = "timed_out", f"mca didn't finish within {record['request']['timeout_s']}s"
    except Interrupted:
        status, error = "interrupted", "the relay was stopped before mca finished"
    except (Fail, OSError, ValueError, subprocess.SubprocessError) as exc:
        status, error = getattr(exc, "status", "error"), str(exc)
    finally:
        # Cleanup itself must not be interrupted halfway through the escalation.
        for sig in STOP_SIGNALS:
            signal.signal(sig, signal.SIG_IGN)
        try:
            if proc is not None:
                child = child or process_identity(proc.pid)
                stopped = stop_group(child, proc=proc, owned=True) if child else proc.poll() is not None
                if not stopped:
                    status, error = "orphaned", "execution could not be confirmed stopped; inspect the recorded process group"
                if proc.stdin:
                    proc.stdin.close()
                proc.poll()
                record["mca"]["exit_code"] = proc.returncode
        except (Fail, OSError, subprocess.SubprocessError) as exc:
            status, error = "orphaned", f"could not confirm process cleanup: {exc}"
        finally:
            for sig, handler in handlers.items():
                signal.signal(sig, handler)

    stdout = Path(files["stdout"]).read_text(errors="replace") if Path(files["stdout"]).exists() else ""
    stderr = Path(files["stderr"]).read_text(errors="replace") if Path(files["stderr"]).exists() else ""
    status, error = read_result(record, stdout, stderr, status, error)
    observe(record, root, before)
    return finish(record, status, error)


def cmd_exec(args):
    """Internal gated exec: no model starts unless the owner persisted our identity."""
    signal.pthread_sigmask(signal.SIG_UNBLOCK, STOP_SIGNALS)
    if os.read(sys.stdin.fileno(), 1) != b"G":
        return 1
    record = require_run(args.run_id)
    if not same_process(record.get("child")) or record["child"]["pid"] != os.getpid():
        raise Fail("mca launch ownership was not recorded")
    argv = json.loads(Path(record["files"]["run_dir"], "command.json").read_text())
    os.execve(argv[0], argv, worker_environment(os.environ, record["request"]))
