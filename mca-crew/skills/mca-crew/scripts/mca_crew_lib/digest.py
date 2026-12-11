"""The short view of a run that commands print by default: what the calling agent acts on, nothing else.

The full record stays in run.json (`--full`, or MCA_CREW_OUTPUT=full). Every token printed here is read
by the calling agent, often a far more expensive model than the worker, so empty fields are dropped and
the ledger, process and request details are left to the file.
"""

from __future__ import annotations

import os
from datetime import datetime

from .constants import ACTIVE
from .util import emit


def wants_full(args):
    return bool(getattr(args, "full", False)) or os.environ.get("MCA_CREW_OUTPUT") == "full"


def _elapsed(record):
    start = record.get("started_at") or record.get("created_at")
    try:
        began = datetime.fromisoformat(start.replace("Z", "+00:00"))
        end = record.get("finished_at")
        ended = datetime.fromisoformat(end.replace("Z", "+00:00")) if end else datetime.now(began.tzinfo)
        return int((ended - began).total_seconds())
    except (AttributeError, TypeError, ValueError):
        return None


def _model(record):
    mca, target = record.get("mca") or {}, record.get("target") or {}
    provider = mca.get("provider") or target.get("provider")
    model = mca.get("model") or target.get("alias") or target.get("id")
    label = "/".join(part for part in (provider, model) if part) or "mca default"
    return f"{label} ({mca['effort']})" if mca.get("effort") else label


def _cost(record):
    cost = (record.get("mca") or {}).get("cost") or {}
    run = cost.get("run")
    if not isinstance(run, (int, float)):
        return None
    amount = f"{run:.4f}".rstrip("0").rstrip(".") if run >= 0.0001 or run == 0 else f"{run:.2g}"
    return f"{amount} {cost.get('currency') or ''}".strip()


def _prune(value):
    if isinstance(value, dict):
        return {k: _prune(v) for k, v in value.items() if v not in (None, "", [], {})}
    if isinstance(value, list):
        return [_prune(v) for v in value]
    return value


def flags(record):
    """Everything the calling agent must not miss, one line each."""
    out = []
    if record.get("error"):
        out.append(f"error: {record['error']}")
    if record.get("report_error") and not record.get("error"):
        out.append(f"report: {record['report_error']}")
    observed = record.get("observed") or {}
    if observed.get("read_only_violation"):
        files = ", ".join(observed.get("changed_files") or []) or "HEAD moved"
        evidence = record.get("evidence") or {}
        counts, dropped = evidence.get("counts") or {}, evidence.get("dropped") or {}
        if evidence and not counts.get("files_written") and not dropped.get("writes"):
            out.append(f"files changed in the folder during this read-only run ({files}), but mca's activity ledger "
                       "records no writes by mca: most likely you or the user edited them meanwhile; check before blaming mca")
        else:
            out.append(f"READ-ONLY VIOLATION: files changed during this read-only run ({files}); "
                       "mca's tools could not write, so check `git diff` and tell the user")
    elif record["mode"] != "implement" and record["status"] == "completed" and observed.get("read_only_violation") is None:
        out.append("the read-only check couldn't cover this folder fully; inspect `git status` yourself")
    if observed.get("error"):
        out.append(f"git observation failed: {observed['error']}")
    if observed.get("commits"):
        label = ("COMMITS since the worktree's base, possibly from before this session"
                 if (record.get("worktree") or {}).get("reused_from") else "COMMITS were made")
        out.append(f"{label}: " + "; ".join(observed["commits"]))
    for denial in (record.get("mca") or {}).get("permission_denials") or []:
        out.append(f"denied: {str(denial.get('input') or denial.get('tool'))[:160]}")
    evidence = record.get("evidence") or {}
    for check in evidence.get("checks") or []:
        if check.get("verdict") in ("contradicted", "never_ran"):
            out.append(f"evidence: check {check['command']!r} claimed {check.get('claimed')}, "
                       f"ledger says {check['verdict']} ({check.get('observed')})")
    for cite in evidence.get("citations") or []:
        if cite.get("seen") in ("line_not_read", "file_not_read"):
            what = "a line it never read" if cite["seen"] == "line_not_read" else "a file it never read"
            out.append(f"unread: {cite.get('file')}:{cite.get('line')} cites {what} (maybe from a grep preview); "
                       "open it before relying on it")
    for note in record.get("notes") or []:
        # The evidence notes are already spelled out above, one line per check or citation.
        if not note.startswith("mca's activity ledger disagrees") and "never read with its read tool" not in note:
            out.append(note)
    return out


def show(payload, args, code=0):
    """Print one record, or a list of them, short unless the caller asked for the full record."""
    if not wants_full(args):
        payload = [digest(r) for r in payload] if isinstance(payload, list) else digest(payload)
    return emit(payload, code)


def digest(record):
    """The short view of one run record."""
    status = record["status"]
    view = {"run_id": record["run_id"], "status": status, "mode": record["mode"], "model": _model(record),
            "elapsed_s": _elapsed(record)}
    if status in ACTIVE and status != "orphaned":
        view["next"] = f"status {record['run_id']} --wait <seconds>"
        return view
    view["cost"] = _cost(record)
    worktree = record.get("worktree")
    if worktree:
        view["worktree"] = {"path": worktree.get("path"), "branch": worktree.get("branch"),
                            "base": (worktree.get("base") or "")[:12], "reused_from": worktree.get("reused_from")}
    else:
        view["cwd"] = record.get("cwd")
    view["claimed"] = record.get("claimed")
    if record.get("claimed") is None and (record.get("mca") or {}).get("answer"):
        view["answer"] = record["mca"]["answer"]
    if record["mode"] == "implement":
        view["changed_files"] = (record.get("observed") or {}).get("changed_files")
    stop = (record.get("mca") or {}).get("stop_reason")
    if stop and stop != "done":
        view["stop_reason"] = stop
    view["flags"] = flags(record)
    verification = record.get("verification") or {}
    if verification.get("verdict") not in (None, "pending"):
        view["verdict"] = verification["verdict"]
    view["record"] = (record.get("files") or {}).get("run_dir")
    return _prune(view)
