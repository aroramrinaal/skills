"""Compare mca's report with its activity ledger (`mca run --include-activity`).

The ledger is what mca itself saw happen: bash commands with their exit codes, and the line
ranges of files the worker read. A cheap model's report can still claim a check passed that
failed or never ran, or cite a line it never looked at; this module finds those.
It only adds evidence to the record. It never changes the run's status or the claim.
"""

from __future__ import annotations

import os

# What a claimed check's own runs show, from the last matching command.
PASSED, FAILED, TIMED_OUT, ERROR, NOT_RUN, UNKNOWN = "passed", "failed", "timed_out", "error", "not_run", "unknown"


def _norm(command):
    return " ".join(str(command or "").split())


def _segments(command):
    """Token lists of a command's chained or piped parts (`a && b | c` -> [a], [b], [c])."""
    text = _norm(command)
    for separator in ("&&", "||", ";", "|"):
        text = text.replace(separator, "\n")
    return [part.split() for part in text.split("\n") if part.strip()]


def _prefix(a, b):
    return bool(a) and bool(b) and (a == b[:len(a)] or b == a[:len(b)])


def _runs_of(command, commands):
    """The ledger's runs of a claimed command: exact (whitespace-normalized) first, then by tokens.

    The fallback matches when one command's tokens start the other's within a chained part, so
    `pytest -q` matches a run of `pytest -q tests/ 2>&1` or `cd app && pytest -q`, while `ls`
    never matches `pytest tests/ls_test.py`.
    """
    wanted = _norm(command)
    if not wanted:
        return []
    exact = [c for c in commands if _norm(c.get("command")) == wanted]
    if exact:
        return exact
    claimed = _segments(wanted)
    return [c for c in commands
            if any(_prefix(mine, theirs) for mine in claimed for theirs in _segments(c.get("command")))]


def _outcome(run):
    if run.get("timed_out"):
        return TIMED_OUT
    if run.get("ok") is False:
        return ERROR
    if run.get("exit_code") == 0:
        return PASSED
    return FAILED if isinstance(run.get("exit_code"), int) else UNKNOWN


def compare_checks(checks, commands, dropped=0):
    """One entry per claimed `passed`/`failed` check: what the ledger shows and whether it agrees."""
    results = []
    for check in checks or []:
        claimed = check.get("status")
        if claimed not in (PASSED, FAILED):
            continue  # not_run and denied claim nothing about a result
        runs = _runs_of(check.get("command"), commands)
        if runs:
            observed = _outcome(runs[-1])
            last = runs[-1]
            entry = {"command": check.get("command"), "claimed": claimed, "observed": observed,
                     "exit_code": last.get("exit_code"), "runs": len(runs),
                     "ran_as": last.get("command") if _norm(last.get("command")) != _norm(check.get("command")) else None}
        else:
            # The ledger keeps the most recent commands; with some dropped, an old run may be missing.
            observed = UNKNOWN if dropped else NOT_RUN
            entry = {"command": check.get("command"), "claimed": claimed, "observed": observed,
                     "exit_code": None, "runs": 0, "ran_as": None}
        if observed == claimed:
            entry["verdict"] = "consistent"
        elif observed in (NOT_RUN,):
            entry["verdict"] = "never_ran"
        elif observed == UNKNOWN:
            entry["verdict"] = "unknown"
        else:
            entry["verdict"] = "contradicted"
        results.append(entry)
    return results


def _relative(path, cwd):
    path = str(path or "").strip()
    if path.startswith("./"):
        path = path[2:]
    if os.path.isabs(path) and cwd:
        try:
            rel = os.path.relpath(os.path.realpath(path), os.path.realpath(cwd))
        except ValueError:
            return path
        return path if rel.startswith("..") else rel
    return path


def compare_citations(findings, reads, cwd, dropped=0, writes=(), complete=True):
    """One entry per finding that cites a file and line: was that line among the lines read?

    `complete` is False when part of the chat has no ledger, so a line not found here may have been read there.

    grep output also shows lines, so an unread citation is a reason to look, not proof of a
    made-up finding.
    """
    ranges = {}
    for read in reads or []:
        ranges.setdefault(_relative(read.get("path"), cwd), []).extend(
            r for r in read.get("lines") or [] if isinstance(r, list) and len(r) == 2)
    written = {_relative(w.get("path"), cwd) for w in writes or [] if isinstance(w, dict)}
    results = []
    for finding in findings or []:
        path, line = finding.get("file"), finding.get("line")
        if not path or type(line) is not int:
            continue
        spans = ranges.get(_relative(path, cwd))
        if _relative(path, cwd) in written and not any(start <= line <= end for start, end in spans or []):
            seen = "written"  # mca made or edited the file, so it knows its contents without reading them
        elif spans is None:
            seen = "unknown" if dropped or not complete else "file_not_read"
        elif any(start <= line <= end for start, end in spans):
            seen = "read"
        else:
            seen = "line_not_read" if complete else "unknown"
        results.append({"file": path, "line": line, "title": finding.get("title"), "seen": seen})
    return results


def _entries(activity, key):
    return [item for item in activity.get(key) or [] if isinstance(item, dict)]


def _dropped(activity):
    return activity["dropped"] if isinstance(activity.get("dropped"), dict) else {}


def compare(claimed, activity, cwd, earlier=(), complete=True):
    """Evidence for a record: per-check and per-citation results, counts, and notes worth passing on.

    `earlier` are the ledgers of previous runs in the same chat (records.earlier_activity). They count for
    citations, since the worker still knows what it read then. Checks and counts are this run's alone: a test
    that passed before a follow-up's edits says nothing about the code now.
    """
    dropped = _dropped(activity)
    commands, reads = _entries(activity, "commands"), _entries(activity, "reads")
    chat = [activity, *earlier]
    checks = compare_checks((claimed or {}).get("checks"), commands, dropped.get("commands") or 0)
    citations = compare_citations((claimed or {}).get("findings"), [r for a in chat for r in _entries(a, "reads")], cwd,
                                  sum(_dropped(a).get("reads") or 0 for a in chat),
                                  [w for a in chat for w in _entries(a, "writes")], complete)
    counts = {
        "commands_run": len(commands),
        "commands_failed": sum(1 for c in commands if _outcome(c) != PASSED),
        "files_read": len(reads),
        "searches": len(activity.get("searches") or []),
        "files_written": len(activity.get("writes") or []),
        "web_calls": len(activity.get("web") or []),
        "contradicted": sum(1 for c in checks if c["verdict"] == "contradicted"),
        "never_ran": sum(1 for c in checks if c["verdict"] == "never_ran"),
        "unread_citations": sum(1 for c in citations if c["seen"] in ("file_not_read", "line_not_read")),
    }
    notes = []
    bad = [c["command"] for c in checks if c["verdict"] in ("contradicted", "never_ran")]
    if bad:
        notes.append("mca's activity ledger disagrees with the report's checks (see evidence.checks): "
                     + "; ".join(str(command) for command in bad[:5]))
    if counts["unread_citations"]:
        notes.append(f"{counts['unread_citations']} finding(s) cite lines mca never read with its read tool "
                     "(see evidence.citations); confirm them before passing them on.")
    return {"available": True, "checks": checks, "citations": citations, "counts": counts,
            "dropped": dropped or None}, notes
