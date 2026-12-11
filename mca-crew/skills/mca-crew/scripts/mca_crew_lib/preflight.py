"""`preflight` and `models`: what the installed mca can do, without a model call."""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import tempfile

from .errors import Fail
from .util import crew_home, depth_state, emit
from .discovery import has_feature, info_problems, mca_bin, mca_info, models_of, new_session_id, providers
from .processes import process_identity


def state_check(report):
    try:
        crew_home().mkdir(parents=True, exist_ok=True, mode=0o700)
        with tempfile.TemporaryFile(dir=crew_home()) as probe:
            probe.write(b"crew")
        report["state_writable"] = True
    except OSError:
        report["notes"].append("The state directory is not writable.")
    try:
        report["process_inspection"] = process_identity(os.getpid()) is not None
    except (OSError, Fail, subprocess.SubprocessError):
        report["notes"].append("Process inspection with ps is required for safe cancellation.")


def cmd_preflight(args):
    binary = mca_bin()
    config = args.config or os.environ.get("MCA_CREW_CONFIG")
    depth, max_depth = depth_state()
    report = {
        "ok": False, "mca": binary, "version": None, "config_path": None, "data_dir": None,
        "default": None, "ready_providers": [], "providers": [], "sandbox_backend": None, "web": None,
        "git": shutil.which("git"), "python": platform.python_version(),
        "state_dir": str(crew_home()), "state_writable": False, "process_inspection": False,
        "depth": depth, "max_depth": max_depth, "notes": [],
    }
    state_check(report)
    if not binary:
        report["notes"].append("mca not found. Install Minimal Coding Agent, or set MCA_CREW_BIN.")
        return emit(report, 127)
    try:
        info = mca_info(binary, config)
    except Fail as exc:
        report["notes"].append(str(exc))
        return emit(report, 1)
    problems = info_problems(info)
    report["notes"] += [p + ". Update mca (`mca update`); no weaker fallback is used." for p in problems]
    headless = info.get("headless") or {}
    report.update(version=info.get("version"), config_path=info.get("config_path"),
                  data_dir=os.environ.get("MCA_CREW_DATA_DIR") or info.get("data_dir"),
                  sandbox_backend=headless.get("sandbox_backend"), features=headless.get("features"))
    web = info.get("web") if isinstance(info.get("web"), dict) else {}
    report["web"] = {"search_ready": web.get("search_ready"), "fetch_ready": web.get("fetch_ready")}
    table = providers(info)
    report["providers"] = [{"id": pid, "has_key": bool(p.get("has_key")), "api_key_env": p.get("api_key_env"),
                            "currency": p.get("currency"), "default_model": p.get("default_model")}
                           for pid, p in table.items()]
    report["ready_providers"] = [pid for pid, p in table.items() if p.get("has_key")]
    default_id = info.get("default_provider")
    report["default"] = {"provider": default_id, "model": info.get("default_model"), "effort": info.get("default_effort")}
    session_ok = False
    if not problems:
        try:
            new_session_id(binary)
            session_ok = True
        except Fail as exc:
            report["notes"].append(str(exc))
    if not report["ready_providers"]:
        report["notes"].append("No configured provider has its API key set in this environment. "
                               "Export one (see providers[].api_key_env).")
    elif default_id in table and not table[default_id].get("has_key"):
        report["notes"].append(f"The default provider {default_id!r} is missing {table[default_id].get('api_key_env')}; "
                               f"pass --provider {report['ready_providers'][0]} on runs.")
    if not has_feature(info, "activity"):
        report["notes"].append("This mca has no activity ledger (--include-activity), so the relay can't check "
                               "the report's claimed checks against what really ran. Update mca for that.")
    if not has_feature(info, "session-messages"):
        report["notes"].append("This mca has no `sessions messages`, so `relay.py messages` is unavailable. "
                               "Update mca for that.")
    if not report["sandbox_backend"]:
        report["notes"].append("No OS sandbox backend (sandbox-exec or bwrap) was found, so --sandbox is unavailable.")
    if not report["git"]:
        report["notes"].append("git is required for worktrees and the read-only tripwire.")
    if depth >= max_depth:
        report["notes"].append("This shell is already inside an mca-crew worker (MCA_CREW_DEPTH reached "
                               "MCA_CREW_MAX_DEPTH), so runs are refused here: do the task directly.")
    report["ok"] = all((not problems, session_ok, report["ready_providers"], report["git"],
                        report["state_writable"], report["process_inspection"], depth < max_depth))
    return emit(report, 0 if report["ok"] else 1)


def cmd_models(args):
    binary = mca_bin()
    if not binary:
        raise Fail("mca not found. Install Minimal Coding Agent, or set MCA_CREW_BIN.", 127, "mca_unavailable")
    info = mca_info(binary, args.config or os.environ.get("MCA_CREW_CONFIG"))
    table = providers(info)
    if args.provider and args.provider not in table:
        raise Fail(f"--provider {args.provider!r} isn't configured; configured providers: {', '.join(sorted(table))}")
    rows = []
    for pid, provider in table.items():
        if (args.provider and pid != args.provider) or (args.ready_only and not provider.get("has_key")):
            continue
        for alias, model in models_of(provider).items():
            rows.append({
                "provider": pid, "alias": alias, "qualified": f"{pid}/{alias}", "id": model.get("id"),
                "has_key": bool(provider.get("has_key")), "currency": provider.get("currency"),
                "efforts": model.get("efforts") or provider.get("efforts") or [],
                "default_effort": model.get("default_effort") or provider.get("default_effort"),
                "vision": model.get("vision"), "context_window": model.get("context_window"),
                "default": alias == provider.get("default_model"),
                "routes_raw_ids": bool(provider.get("upstream_routing")),
            })
    default = {"provider": info.get("default_provider"), "model": info.get("default_model"),
               "effort": info.get("default_effort")}
    if args.full:
        return emit({"default": default, "models": rows})
    return emit({"default": f"{default['provider']}/{default['model']}", "providers": compact_providers(table, rows)})


def compact_providers(table, rows):
    """One entry per provider: key, currency, default alias, and each alias with its effort levels.

    The short form callers read to pick --model and --effort; `models --full` keeps one row per model."""
    out = {}
    for row in rows:
        pid = row["provider"]
        entry = out.setdefault(pid, {"key": row["has_key"], "currency": row["currency"],
                                     "default": table[pid].get("default_model"), "models": {}})
        entry["models"][row["alias"]] = " ".join(row["efforts"])
    return out
