"""Build and validate a run request: inheritance on resume, bash rules, limits, and checks against `mca info`."""

from __future__ import annotations

import math
import os
import re
from pathlib import Path

from .constants import (
    ACTIVE, AUTO_COMPACT_PERCENT, AUTO_COMPACT_TOKENS, COMPACT_RE, DEFAULT_REQUEST, READ_ONLY_MODES, DURATION_RE,
    EFFORT_RE, MODEL_RE, PROVIDER_RE, SES_ID_RE,
)
from .errors import Fail
from .policy import normalize_rule
from .discovery import has_feature, providers, resolve_model
from .followup import fresh_command, same_model, session_model, unchanged_fork_target


def resolve_dir(value):
    path = Path(value or os.getcwd()).expanduser().resolve()
    if not path.is_dir():
        raise Fail(f"{path} is not a folder")
    return path


def resolve_resume(args, previous):
    """Where and how to continue an earlier session: (mode, cwd, worktree, resume_from)."""
    if args.worktree or args.base:
        raise Fail("--worktree and --base can't be combined with --resume; the run continues where the session started")
    if previous:
        if previous["status"] in ACTIVE:
            raise Fail(f"run {previous['run_id']} is still active; inspect status or cancel it first")
        if args.mode and args.mode != previous["mode"]:
            raise Fail(f"run {previous['run_id']} is a {previous['mode']} run; start a new run to switch modes")
        session_id = previous["mca"]["session_id"]
        if not session_id:
            raise Fail(f"run {previous['run_id']} has no mca session id to resume")
        if not Path(previous["cwd"]).is_dir():
            raise Fail(f"{previous['cwd']} no longer exists, so its session can't be resumed there")
        resume_from = {"run_id": previous["run_id"], "session_id": session_id}
        return previous["mode"], Path(previous["cwd"]), previous["worktree"], resume_from
    if not SES_ID_RE.fullmatch(args.resume):
        raise Fail(f"no run or session found for {args.resume!r}")
    if args.mode not in READ_ONLY_MODES:
        raise Fail("to resume a session the relay didn't start, pass --mode review (or scout) and the --cwd it ran in")
    return args.mode, resolve_dir(args.cwd), None, {"run_id": None, "session_id": args.resume}


def parse_duration(value):
    if value is None:
        return None
    match = DURATION_RE.fullmatch(value.strip())
    if not match:
        raise Fail("--max-duration takes 90s, 30m, 1h or a number of seconds")
    return int(match.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[match.group(2)]


def auto_compact_at(target):
    """The --compact-at for a run that names none: the lower of a token count and a share of the window.

    mca caps a token count at 95% of the window, so it is also safe when only mca knows the window.
    """
    window = (target or {}).get("context_window")
    if window and window * AUTO_COMPACT_PERCENT / 100 < AUTO_COMPACT_TOKENS:
        return str(AUTO_COMPACT_PERCENT)
    return f"{AUTO_COMPACT_TOKENS // 1000}k"


def effective_request(args, previous):
    before = (previous or {}).get("request") or {}
    inherited = {**DEFAULT_REQUEST, **before}
    if before and "compact_at_auto" not in before:
        # Older records don't say. 75 was their default, so it counts as automatic unless that run's own flag set it.
        inherited["compact_at_auto"] = (inherited["compact_at"] in (None, "75")
                                        and "compact_at" not in (before.get("overrides") or {}))
    overrides = {}
    fields = (("provider", "provider"), ("model", "model"), ("effort", "effort"),
              ("fallback_model", "fallback_model"), ("openrouter_provider", "openrouter_provider"),
              ("config", "config"), ("max_turns", "max_turns"), ("max_tool_calls", "max_tool_calls"),
              ("max_cost", "max_cost"), ("timeout_s", "timeout"), ("bash_timeout_s", "bash_timeout"),
              ("bash_timeout_max_s", "bash_timeout_max"), ("compact_at", "compact_at"),
              ("sandbox", "sandbox"), ("scrub_env", "scrub_env"), ("web", "web"))
    for field, argument in fields:
        value = getattr(args, argument)
        if value is not None:
            inherited[field] = overrides[field] = value
    if args.compact_at is not None:
        inherited["compact_at_auto"] = False
    if args.max_duration is not None:
        inherited["max_duration_s"] = overrides["max_duration_s"] = parse_duration(args.max_duration)
    if not previous and inherited["config"] is None and os.environ.get("MCA_CREW_CONFIG"):
        inherited["config"] = os.environ["MCA_CREW_CONFIG"]
    if inherited["config"]:
        config = Path(inherited["config"]).expanduser().resolve()
        if not config.is_file():
            raise Fail(f"--config {inherited['config']!r} is not a file")
        inherited["config"] = str(config)
    for field, flag, clear in (("allow", "--allow", args.clear_allow), ("deny", "--deny", args.clear_deny)):
        rules = [] if clear else list(inherited[field])
        new = getattr(args, field)
        if new:
            rules.extend(normalize_rule(rule, flag) for rule in new)
        inherited[field] = list(dict.fromkeys(rules))
        if new is not None or clear:
            overrides[field] = inherited[field]
    dirs = [] if args.clear_add_dir else list(inherited["add_dirs"])
    for folder in args.add_dir or []:
        dirs.append(str(resolve_dir(folder)))
    inherited["add_dirs"] = list(dict.fromkeys(dirs))
    if args.add_dir is not None or args.clear_add_dir:
        overrides["add_dirs"] = inherited["add_dirs"]
    for field, argument in (("deny_read", "deny_read"), ("write_scopes", "write_scope")):
        new = getattr(args, argument, None)
        if new:
            # Kept as given: mca resolves relative paths against the workspace it runs in (a worktree's own).
            inherited[field] = overrides[field] = list(dict.fromkeys([*(inherited.get(field) or []), *new]))
    request = {key: inherited[key] for key in DEFAULT_REQUEST}
    if request["provider"] and not PROVIDER_RE.fullmatch(request["provider"]):
        raise Fail(f"--provider {request['provider']!r} doesn't look like a provider id")
    for field, flag in (("model", "--model"), ("fallback_model", "--fallback-model")):
        if request[field] and not MODEL_RE.fullmatch(request[field]):
            raise Fail(f"{flag} {request[field]!r} doesn't look like a model alias or id")
    if request["effort"] and not EFFORT_RE.fullmatch(request["effort"]):
        raise Fail(f"--effort {request['effort']!r} isn't an effort level")
    hosts = request["openrouter_provider"]
    if hosts and not re.fullmatch(r"[A-Za-z0-9._ -]+(?:,[A-Za-z0-9._ -]+)*", hosts):
        raise Fail("--openrouter-provider takes upstream host names separated by commas")
    for field, flag in (("max_turns", "--max-turns"), ("max_tool_calls", "--max-tool-calls"),
                        ("timeout_s", "--timeout"), ("bash_timeout_s", "--bash-timeout"),
                        ("bash_timeout_max_s", "--bash-timeout-max")):
        if request[field] is not None and request[field] < 1:
            raise Fail(f"{flag} must be at least 1")
    cost = request["max_cost"]
    if cost is not None and (not math.isfinite(cost) or cost <= 0):
        raise Fail("--max-cost must be a finite number greater than 0")
    if request["compact_at"] is not None and not COMPACT_RE.fullmatch(request["compact_at"]):
        raise Fail("--compact-at takes a percentage from 1 to 95 (75 or 75%), a token count (200k), or off")
    if request["max_duration_s"] and request["max_duration_s"] >= request["timeout_s"]:
        raise Fail("--max-duration must be shorter than --timeout, so mca can finish its last answer first")
    request["overrides"] = overrides
    return request


def check_against_info(request, info, previous, fork, resume_from):
    """Validate provider, model, effort, sandbox and keys before anything starts.

    Returns what the run will use: {"provider", "model", "alias", "known", "currency", ...}.
    """
    notes = []
    locked = resume_from and not fork
    switches = request["overrides"].get("provider") or request["overrides"].get("model")
    if locked:
        # mca keeps a continued session's provider and model; only a fork may switch.
        session = (previous or {}).get("mca") or {}
        before = (previous or {}).get("request") or {}
        provider = session.get("provider") or before.get("provider")
        model = session.get("model") or before.get("model")
        asked_provider, asked_model = request["overrides"].get("provider"), request["overrides"].get("model")
        same = True
        if asked_provider and asked_provider not in (provider, before.get("provider")):
            same = False
        if same and asked_model and asked_model not in (model, before.get("model")):
            try:
                same = resolve_model(info, asked_provider or provider, asked_model)["id"] in (
                    model, resolve_model(info, provider, model)["id"] if model else None)
            except Fail:
                same = False
        if not same:
            command = fresh_command(previous, asked_provider, asked_model, request["overrides"].get("effort"))
            raise Fail("mca keeps a session's provider and model on resume. For a different model, start a fresh "
                       f"session with a self-contained brief: `{command}`. To stay on the session's model, leave "
                       "--provider and --model out. Add --fork only if the new model needs the old conversation")
        asked_effort = request["overrides"].get("effort")
        if asked_effort and asked_effort not in (session.get("effort"), before.get("effort")):
            raise Fail("mca keeps a session's effort on resume; add --fork to continue at another effort, "
                       "or leave --effort out")
        target = resolve_model(info, provider, model) if (provider or model) else None
    elif fork and not switches:
        target = unchanged_fork_target(request, info, previous)
    else:
        if fork and request["provider"] and not request["overrides"].get("provider") \
                and not resolve_model(info, request["provider"], request["model"])["known"] \
                and resolve_model(info, None, request["model"])["known"]:
            request["provider"] = None  # inherited with the old model; the new one is another provider's
        target = resolve_model(info, request["provider"], request["model"])
        if target["shorthand"]:
            # Record what actually runs, so resume, `list` and the report name the real model.
            request["provider"], request["model"] = target["provider"], target["alias"]
            notes.append(f"--model {target['shorthand']!r} resolved to {target['provider']}/{target['alias']}.")
    if target:
        if target["has_key"] is False:
            ready = [pid for pid, p in providers(info).items() if p.get("has_key")]
            raise Fail(f"provider {target['provider']!r} has no API key here ({target['api_key_env']} is unset); "
                       + (f"ready providers: {', '.join(ready)}" if ready else "no provider has a key"),
                       1, "provider_unavailable")
        effort = request["effort"]
        if effort and target["efforts"] and effort not in target["efforts"]:
            raise Fail(f"--effort {effort!r} isn't offered by {target['provider']}/{target['alias'] or target['id']}; "
                       f"choose from: {', '.join(target['efforts'])}")
        if not target["known"] and not locked and request["model"]:
            notes.append(f"Model {request['model']!r} isn't in {target['provider']}'s configured aliases; it is "
                         "passed to the provider as a raw model id.")
    # A resume keeps its limit. A fork onto another model keeps only an explicit one: an automatic one was
    # worked out for the old model's window.
    moved = fork and switches and not same_model(info, target, session_model(previous))
    if request["compact_at"] is None or (moved and request["compact_at_auto"]):
        request["compact_at"] = auto_compact_at(target)
    if request["sandbox"]:
        if not (info.get("headless") or {}).get("sandbox_backend") or not has_feature(info, "sandbox"):
            raise Fail("--sandbox needs sandbox-exec (macOS) or bwrap (Linux), and this mca reports none",
                       1, "sandbox_unavailable")
    for field, flag, feature in (("deny_read", "--deny-read", "deny-read"), ("write_scopes", "--write-scope", "write-scope")):
        if request[field]:
            if not has_feature(info, feature):
                raise Fail(f"this mca lacks the {feature} feature; update mca", 1, "mca_incompatible")
            if not request["sandbox"]:
                raise Fail(f"{flag} holds bash to its paths only inside the OS sandbox; add --sandbox")
    for feature, wanted in (("compact-at", request["compact_at"] != "off"),
                            ("fallback-model", bool(request["fallback_model"]))):
        if wanted and not has_feature(info, feature):
            raise Fail(f"this mca lacks the {feature} feature; update mca", 1, "mca_incompatible")
    if request["web"]:
        web = info.get("web") or {}
        if not (web.get("search_ready") or web.get("fetch_ready")):
            notes.append("--web was asked for, but mca reports no ready web search or fetch backend.")
    return target, notes
