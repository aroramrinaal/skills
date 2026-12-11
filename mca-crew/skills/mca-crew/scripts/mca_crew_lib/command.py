"""Translate a run record into the `mca run` command line and the worker's environment.

New mca run flags land here (and in request.py for validation and cli.py for the relay flag)."""

from __future__ import annotations

from .constants import READ_ONLY_MODES
from .util import data_dir_environment, depth_state
from .policy import (
    BASIC_ALLOW, BUILT_IN_DENY, GIT_READ_ALLOW, HOST_CONTROL_PREFIXES, HOST_CONTROL_VARIABLES,
    IMPLEMENT_TOOLS, MCA_VARIABLES_DROPPED, NEVER_TOOLS, REVIEW_TOOLS, WEB_TOOLS,
)
from .discovery import config_args, has_feature
from .labels import session_tags, session_title


def auto_max_duration(timeout_s):
    """A --max-duration that leaves time for mca's forced final answer before the relay's own timeout.

    mca stops hard 10% after --max-duration (at least 30 s, at most 2 minutes). The relay keeps a
    further 30 s for the result to be written, so a slow run still ends with a structured report.
    """
    if timeout_s < 120:
        return None
    duration = timeout_s
    while duration > 30:
        grace = min(max(duration * 0.1, 30), 120)
        if duration + grace + 30 <= timeout_s:
            return int(duration)
        duration -= 5
    return None


def mca_args(record, info, files):
    """The `mca run` argv for a run. The brief goes in on stdin (`-`)."""
    mode, request = record["mode"], record["request"]
    plan = mode in READ_ONLY_MODES
    tools = list(REVIEW_TOOLS if plan else IMPLEMENT_TOOLS)
    if request["web"]:
        tools += WEB_TOOLS
    disallowed = list(NEVER_TOOLS) + (["write", "edit"] if plan else [])
    allow = list(dict.fromkeys(GIT_READ_ALLOW + BASIC_ALLOW + request["allow"]))
    deny = list(dict.fromkeys(BUILT_IN_DENY + request["deny"]))
    args = [
        "run", "--output-format", "json", "--bare", "--keep-incomplete", "--include-patch",
        "--cwd", record["cwd"],
        "--mode", "plan" if plan else "build",
        "--tools", ",".join(tools),
        "--disallowed-tools", ",".join(disallowed),
        "--bash-permission", "allow",
    ]
    for rule in allow:
        args += ["--bash-allow", rule]
    for rule in deny:
        args += ["--bash-deny", rule]
    args += [
        "--json-schema", "@" + files["schema"],
        "--append-system-prompt-file", files["worker_prompt"],
        "--max-turns", str(request["max_turns"]),
        "--max-tool-calls", str(request["max_tool_calls"]),
        "--bash-timeout", str(request["bash_timeout_s"]),
    ]
    if request["bash_timeout_max_s"] and request["bash_timeout_max_s"] > request["bash_timeout_s"]:
        args += ["--bash-timeout-max", str(request["bash_timeout_max_s"])]
    if has_feature(info, "recover-length"):
        args.append("--recover-length")
    if has_feature(info, "activity"):
        args.append("--include-activity")  # lets the relay check the report against what mca saw run
    if request["scrub_env"]:
        args.append("--scrub-env")
    if request["sandbox"]:
        args.append("--sandbox")
    if not request["web"] and has_feature(info, "no-web"):
        args.append("--no-web")  # web tools are never built, whatever the user's /web or config says
    if request["compact_at"] and request["compact_at"] != "off":
        args += ["--compact-at", request["compact_at"]]
    if request["max_cost"] is not None:
        args += ["--max-cost", repr(request["max_cost"])]
    duration = request["max_duration_s"] or auto_max_duration(request["timeout_s"])
    if duration:
        args += ["--max-duration", f"{duration}s"]
    if request["fallback_model"]:
        args += ["--fallback-model", request["fallback_model"]]
    if request["openrouter_provider"]:
        args += ["--openrouter-provider", request["openrouter_provider"]]
    args += config_args(request["config"])
    for folder in request["add_dirs"]:
        args += ["--add-dir", folder]
    for path in request.get("deny_read") or []:
        args += ["--deny-read", path]
    for path in request.get("write_scopes") or []:
        args += ["--write-scope", path]
    for path in record.get("attach") or []:
        args += ["--attach", path]
    for path in record.get("images") or []:
        args += ["--image", path]
    resume = request["resume_from"]
    if resume and not request["fork"]:
        # A continued session keeps its provider and model; mca refuses --model with -r alone.
        args += ["-r", resume["session_id"]]
    else:
        if resume:
            args += ["-r", resume["session_id"], "--fork"]
        else:
            args += ["--session-id", record["mca"]["session_id"]]
        args += ["--title", session_title(record)]
        if has_feature(info, "tags"):
            for tag in session_tags(record, info):
                args += ["--tag", tag]
        if request["provider"]:
            args += ["--provider", request["provider"]]
        if request["model"]:
            args += ["--model", request["model"]]
        # A plain resume keeps the session's effort; mca ignores --effort there.
        if request["effort"]:
            args += ["--effort", request["effort"]]
    args.append("-")
    return args


def worker_environment(environ, request):
    env = dict(environ)
    for name in list(env):
        if name in HOST_CONTROL_VARIABLES or name in MCA_VARIABLES_DROPPED or name.startswith(HOST_CONTROL_PREFIXES):
            env.pop(name, None)
    if request.get("compact_at") == "off":
        env["MCA_COMPACT_AT"] = "off"  # also overrides a worker default from the environment or config
    if environ.get("MCA_SESSION_ID") and not environ.get("MCA_PARENT_SESSION_ID"):
        # Dropped above so the worker is its own session, but kept as its parent: mca's session tree links them.
        env["MCA_PARENT_SESSION_ID"] = environ["MCA_SESSION_ID"]
    env.update(data_dir_environment(environ))
    depth, _ = depth_state()
    env["MCA_CREW_DEPTH"] = str(depth + 1)
    return env
