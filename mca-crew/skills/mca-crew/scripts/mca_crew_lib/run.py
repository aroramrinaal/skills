"""`run`: validate a request, reserve the session or worktree, write the record, and start mca."""

from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
from datetime import datetime
from pathlib import Path

from .constants import READ_ONLY_MODES, RECORD_SCHEMA, RELAY_SCRIPT, SKILL_DIR
from .errors import Fail
from .util import depth_state, emit, now, runs_dir
from .report import REPORT_SCHEMA
from .hosts import detect_host
from .prompts import mode_rules, worker_rules
from .discovery import mca_bin, new_session_id, require_info
from .command import auto_max_duration
from .gitops import create_worktree, git_root
from .processes import process_identity
from .records import assert_available, find_run, save, state_lock
from .execution import execute, wait_for
from .digest import show
from .followup import check_fork, resolve_reuse
from .request import check_against_info, effective_request, resolve_dir, resolve_resume


def cmd_run(args):
    depth, max_depth = depth_state()
    if depth >= max_depth:
        raise Fail("mca-crew runs can't nest this deep (MCA_CREW_DEPTH reached MCA_CREW_MAX_DEPTH): "
                   "you are already an mca-crew worker, so do the task directly", 2, "recursion_blocked")
    reuse = args.reuse_worktree is not None
    if reuse and (args.resume or args.fork or args.worktree or args.base):
        raise Fail("--reuse-worktree starts a fresh session in an existing worktree; it can't be combined with "
                   "--resume, --fork, --worktree or --base")
    if args.fork and not args.resume:
        raise Fail("--fork needs --resume")
    if args.allow_large_fork and not args.fork:
        raise Fail("--allow-large-fork needs --fork")
    try:
        brief = sys.stdin.read() if args.brief == "-" else Path(args.brief).expanduser().read_text()
    except OSError as exc:
        raise Fail(f"could not read the brief: {exc}")
    if not brief.strip():
        raise Fail("the brief is empty")
    if len(brief.encode()) > 9 * 1024 * 1024:
        raise Fail("the brief is over 9 MB; attach large files with --attach instead")
    previous = find_run(args.resume) if args.resume else None
    request = effective_request(args, previous)
    if args.resume:
        mode, cwd, worktree, resume_from = resolve_resume(args, previous)
        if args.cwd and resolve_dir(args.cwd) != cwd:
            raise Fail("--cwd differs from the recorded session directory")
    elif reuse:
        mode, worktree, resume_from = "implement", resolve_reuse(args), None
        cwd = Path(worktree["path"])
        if args.cwd and resolve_dir(args.cwd) != cwd.resolve():
            raise Fail("--cwd differs from the reused worktree; leave it out")
    else:
        mode = args.mode or ("implement" if args.worktree else "scout")
        worktree, resume_from = None, None
        if mode == "implement" and not args.worktree:
            raise Fail("implement runs need --worktree NAME, or --reuse-worktree RUN_ID to build on an earlier run")
        if mode in READ_ONLY_MODES and (args.worktree or args.base):
            raise Fail("--worktree and --base only apply to implement runs")
        cwd = resolve_dir(args.cwd)
        # Some hosts run commands from the skill's own folder; never delegate work on it by accident.
        skill_root = SKILL_DIR
        if not args.cwd and (cwd == skill_root or skill_root in cwd.parents):
            raise Fail("the current folder is the mca-crew skill itself; pass --cwd <project folder>")
    images = []
    for image in args.image or []:
        path = Path(image).expanduser()
        path = path if path.is_absolute() else cwd / path
        if not path.is_file():
            raise Fail(f"--image {image!r} is not a file")
        images.append(str(path.resolve()))
    attach = []
    for item in args.attach or []:
        if not item.strip() or any(c in item for c in "\n\r\0"):
            raise Fail(f"--attach {item!r} must be one path, glob or path#start-end")
        attach.append(item.strip())
    binary = mca_bin()
    if not binary:
        raise Fail("mca not found. Install Minimal Coding Agent, or set MCA_CREW_BIN.", 127, "mca_unavailable")
    info = require_info(binary, request["config"])
    background = args.background or args.wait is not None
    request.update(resume_from=resume_from, fork=args.fork, background=background)
    target, notes = check_against_info(request, info, previous, args.fork, resume_from)
    if args.fork:
        notes += check_fork(request, target, info, previous, args.allow_large_fork)
    if images and target and target["vision"] is False:
        raise Fail(f"{target['provider']}/{target['alias']} doesn't take images; pick a model with vision "
                   "(see `relay.py models`)")
    session_id = None if args.resume and args.fork else (resume_from or {}).get("session_id") or new_session_id(binary)
    host = detect_host()
    # Also reserve review access against an active implementation in that checkout.
    # Independent new worktrees do not conflict with work in the source checkout.
    with state_lock():
        if args.resume or reuse or mode in READ_ONLY_MODES:
            assert_available(mode, cwd, (resume_from or {}).get("session_id"))
        if mode == "implement" and not args.resume and not reuse:
            worktree, created_notes = create_worktree(cwd, args.worktree, args.base or "HEAD")
            notes += created_notes
            cwd = Path(worktree["path"])
        if (worktree or {}).get("reused_from"):
            notes.append(f"This session started on top of run {worktree['reused_from']}'s worktree: the observed "
                         "changed_files, commits and diff include earlier work, not only this worker's.")
        if host.get("also_detected"):
            notes.append(f"Variables from several agents are set ({', '.join([host['agent'], *host['also_detected']])}); "
                         f"recorded the host as {host['agent']}. Set MCA_CREW_HOST to name the calling agent.")
        if request["max_duration_s"] is None and auto_max_duration(request["timeout_s"]) is None:
            notes.append("--timeout is under 120 s, so no --max-duration was set: a timeout ends the run "
                         "without a final report.")
        run_id = datetime.now().strftime("%Y%m%d-%H%M%S-") + secrets.token_hex(2)
        run_dir = runs_dir() / run_id
        run_dir.mkdir(parents=True, mode=0o700)
        (run_dir / "brief.md").write_text(brief)
        (run_dir / "schema.json").write_text(json.dumps(REPORT_SCHEMA, indent=2))
        (run_dir / "worker-prompt.md").write_text(f"{worker_rules(host)}\n\n{mode_rules(mode, worktree)}\n")
        record = {
            "schema": RECORD_SCHEMA, "run_id": run_id, "status": "queued",
            "mode": mode, "cwd": str(cwd), "workspace": str(git_root(cwd) or cwd), "worktree": worktree,
            "created_at": now(), "started_at": None, "finished_at": None,
            "host": host, "request": request, "attach": attach, "images": images,
            "target": {key: target.get(key) for key in ("provider", "alias", "id", "known", "currency")} if target else None,
            "mca": {
                "version": info.get("version"), "session_id": session_id, "session_file": None,
                "exit_code": None, "stop_reason": None, "provider": None, "model": None, "effort": None,
                "upstream": None, "upstreams": [], "fallback": None, "turns": None, "tool_calls": None,
                "duration_ms": None, "compactions": None, "context": None, "context_hash": None,
                "kept_incomplete": None, "usage": None, "cost": None, "permission_denials": [],
                "result_error": None, "answer": None,
                "data_dir": os.environ.get("MCA_CREW_DATA_DIR") or info.get("data_dir"),
            },
            "claimed": None, "report_error": None, "evidence": None,
            "observed": {"changed_files": [], "commits": [], "read_only_violation": None, "mca_changes": None},
            "verification": {"verdict": "pending", "checks": [], "notes": None, "at": None},
            "notes": notes, "error": None, "worker_pid": None, "worker": None,
            "launcher": process_identity(os.getpid()), "child": None, "gated_launch": True,
            "files": {"run_dir": str(run_dir), "brief": str(run_dir / "brief.md"),
                      "schema": str(run_dir / "schema.json"), "worker_prompt": str(run_dir / "worker-prompt.md"),
                      "stdout": str(run_dir / "mca.stdout.json"), "stderr": str(run_dir / "mca.stderr.log"),
                      "patch": None},
        }
        save(record)
        if background:
            try:
                with open(run_dir / "worker.log", "ab") as log:
                    worker = subprocess.Popen(
                        [sys.executable, str(RELAY_SCRIPT), "_worker", run_id],
                        stdin=subprocess.DEVNULL, stdout=log, stderr=log, start_new_session=True,
                    )
                record.update(worker_pid=worker.pid, worker=process_identity(worker.pid))
                save(record)  # worker cannot adopt the record until we release the lock
            except OSError as exc:
                record.update(status="error", error=f"could not start worker: {exc}", finished_at=now())
                save(record)
            if record["status"] == "error" or not args.wait:
                return show(record, args, 1 if record["status"] == "error" else 0)
    if background:
        [record] = wait_for([record], args.wait)
        return show(record, args, 0 if record["status"] in ("completed", "queued", "running") else 1)
    record = execute(record)
    return show(record, args, {"completed": 0, "mca_unavailable": 127}.get(record["status"], 1))
