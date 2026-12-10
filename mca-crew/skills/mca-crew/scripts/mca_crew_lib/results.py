"""Read mca's `result` object into the record and compare it with what git shows."""

from __future__ import annotations

import json
import math
from pathlib import Path

from .constants import BUDGET_STOPS, READ_ONLY_MODES
from .errors import Fail
from .report import validate_report
from .gitops import fingerprint, git, git_status
from .evidence import compare
from .records import earlier_activity


def parse_result(stdout):
    """The `result` object that `mca run --output-format json` prints, or None."""
    text = stdout.strip()
    for candidate in [text] + text.splitlines()[::-1] if text else []:
        try:
            data = json.loads(candidate)
        except ValueError:
            continue
        if isinstance(data, dict) and data.get("type") == "result":
            return data
    return None


def denial(item):
    tool_input = item.get("tool_input")
    if not isinstance(tool_input, dict):
        tool_input = {}
    detail = tool_input.get("command") or tool_input.get("path") or tool_input.get("file_path") \
        or tool_input.get("url") or json.dumps(tool_input)
    entry = {"tool": item.get("tool_name"), "input": str(detail)[:300]}
    if isinstance(item.get("rule"), str):
        entry["rule"] = item["rule"]
    if isinstance(item.get("reason"), str):
        entry["reason"] = item["reason"][:300]
    return entry


def number(value):
    return value if type(value) in (int, float) and math.isfinite(value) else None


def read_result(record, stdout, stderr, status, error):
    mca = record["mca"]
    result = parse_result(stdout)
    if result is None:
        if status == "completed":
            status, error = "error", "mca returned no JSON result"
            tail = stderr.strip()[-1500:]
            if tail:
                error += f": {tail}"
        return status, error
    for key in ("session_id", "session_file", "provider", "model", "effort", "upstream", "stop_reason",
                "context_hash", "mca_version"):
        value = result.get(key)
        if isinstance(value, str):
            mca[key] = value
    for key in ("turns", "tool_calls", "duration_ms"):
        mca[key] = number(result.get(key))
    mca["kept_incomplete"] = bool(result.get("kept_incomplete"))
    mca["upstreams"] = [u for u in result.get("upstreams") or [] if isinstance(u, str)]
    mca["result_error"] = result.get("error") if isinstance(result.get("error"), str) else None
    answer = result.get("answer")
    mca["answer"] = answer[:2000] if isinstance(answer, str) and result.get("structured_output") is None else None
    for key in ("fallback", "compactions", "context"):
        mca[key] = result.get(key) if isinstance(result.get(key), dict) else None
    usage = result.get("usage")
    mca["usage"] = ({key: value for key, value in usage.items() if type(value) in (int, float)}
                    if isinstance(usage, dict) else None)
    cost = result.get("cost") if isinstance(result.get("cost"), dict) else {}
    mca["cost"] = {"run": number(cost.get("run")), "session": number(cost.get("session")),
                   "currency": cost.get("currency") if isinstance(cost.get("currency"), str) else None,
                   "complete": cost.get("complete") if isinstance(cost.get("complete"), bool) else None,
                   "unknown": number(cost.get("unknown")),
                   "estimated": cost.get("estimated") if isinstance(cost.get("estimated"), bool) else None}
    denials = result.get("permission_denials")
    mca["permission_denials"] = [denial(item) for item in denials if isinstance(item, dict)] \
        if isinstance(denials, list) else []
    changes = result.get("changes")
    if isinstance(changes, dict):
        patch = changes.get("patch")
        if isinstance(patch, str) and patch:
            patch_path = Path(record["files"]["run_dir"]) / "mca.patch"
            patch_path.write_text(patch)
            record["files"]["patch"] = str(patch_path)
        record["observed"]["mca_changes"] = {
            key: changes.get(key) for key in ("head_before", "head_after", "files_changed", "untracked",
                                              "patch_bytes", "patch_truncated", "patch_file")}
    claimed = result.get("structured_output")
    report_error = validate_report(claimed) if claimed is not None else "no structured_output"
    record["report_error"] = report_error
    record["claimed"] = claimed if report_error is None else None
    activity = result.get("activity")
    if isinstance(activity, dict):
        path = Path(record["files"]["run_dir"]) / "activity.json"
        path.write_text(json.dumps(activity, indent=2))
        record["files"]["activity"] = str(path)
        record["evidence"], notes = compare(record["claimed"], activity, record["cwd"], *earlier_activity(record))
        record["notes"].extend(notes)

    stop, exit_code = mca.get("stop_reason"), mca.get("exit_code")
    if status != "completed":
        return status, error
    if exit_code == 0 and stop in BUDGET_STOPS and report_error is None:
        record["notes"].append(f"mca stopped at its {stop} limit and answered in a last tools-off request; "
                               "the work may be unfinished, so check claimed.status and open_issues.")
        return status, error
    if exit_code == 0 and stop == "done" and report_error is None:
        return status, error
    if stop == "interrupted":
        return "interrupted", mca["result_error"] or "mca was interrupted"
    if stop == "session_busy":
        return "error", "the mca session is open in another mca process (session_busy); wait for it and retry"
    if stop == "max_duration" and exit_code != 0:
        return "timed_out", mca["result_error"] or "mca's hard time limit stopped the task mid-request"
    if exit_code == 0 and report_error:
        return "error", f"mca returned an invalid or missing structured report: {report_error}"
    message = mca["result_error"] or f"mca ended with stop_reason {stop!r} (exit code {exit_code})"
    return "error", message


def observe(record, root, before):
    """Record what git shows, independent of what mca reports."""
    observed = record["observed"]
    try:
        if record["mode"] in READ_ONLY_MODES and root and before:
            after = fingerprint(root)
            paths = set(before["paths"]) | set(after["paths"])
            changed = {p for p in paths if
                       (before["paths"].get(p) is not None and after["paths"].get(p) is not None and
                        before["paths"][p] != after["paths"][p]) or
                       before["index"].get(p) != after["index"].get(p) or
                       before["status"].get(p) != after["status"].get(p)}
            head_changed = before["head"] != after["head"] or before["ref"] != after["ref"]
            observed.update(head_before=before["head"], head_after=after["head"],
                            head_changed=head_changed, coverage_complete=before["complete"] and after["complete"])
            observed["changed_files"] = sorted(changed)
            observed["read_only_violation"] = True if changed or head_changed else (
                False if observed["coverage_complete"] else None)
            if before["head"] and after["head"]:
                observed["commits"] = git(root, "log", "--format=%h %s", f"{before['head']}..{after['head']}").splitlines()
            elif after["head"]:
                observed["commits"] = git(root, "log", "--format=%h %s", after["head"]).splitlines()
        elif record["mode"] == "implement" and record["worktree"]:
            path, base = record["worktree"]["path"], record["worktree"]["base"]
            committed = git(path, "diff", "--name-only", "-z", base, "HEAD").split("\0")
            observed["changed_files"] = sorted(set(git_status(Path(path))) | {p for p in committed if p})
            observed["commits"] = git(path, "log", "--format=%h %s", f"{base}..HEAD").splitlines()
    except Fail as exc:
        observed["error"] = str(exc)
