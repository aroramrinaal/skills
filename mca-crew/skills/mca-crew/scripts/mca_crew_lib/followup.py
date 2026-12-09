"""Follow-ups on earlier work: a fresh session in its worktree, the model a fork runs on, and large forks."""

from __future__ import annotations

import shlex
from pathlib import Path

from .constants import ACTIVE, LARGE_FORK_TOKENS
from .errors import Fail
from .discovery import resolve_model
from .gitops import git_root
from .records import all_records, require_run


def resolve_reuse(args):
    """The worktree a fresh session takes over, with the run it was taken from."""
    previous = require_run(args.reuse_worktree)
    run_id, worktree = previous["run_id"], previous.get("worktree")
    if previous["mode"] != "implement" or not worktree:
        raise Fail(f"run {run_id} is a {previous['mode']} run, so it has no worktree to reuse; "
                   f"start a new run with --cwd {shlex.quote(previous['cwd'])}")
    if args.mode not in (None, "implement"):
        raise Fail("--reuse-worktree starts an implement run; to look at the worktree without changing it, "
                   f"use --mode {args.mode} --cwd {shlex.quote(worktree['path'])}")
    if previous["status"] in ACTIVE:
        raise Fail(f"run {run_id} is still active; inspect status or cancel it first")
    path = Path(worktree["path"])
    root = git_root(path) if path.is_dir() else None
    if not root or root.resolve() != path.resolve():
        raise Fail(f"run {run_id}'s worktree {path} is gone or no longer a git worktree; "
                   "start a new one with --worktree NAME")
    return {**{key: worktree[key] for key in ("repo", "path", "branch", "base")}, "reused_from": run_id}


def fresh_command(previous, provider, model, effort):
    """The command that continues earlier work on another model without its conversation."""
    if not previous:
        parts = ["--mode MODE", "--cwd DIR"]
    elif previous["mode"] == "implement":
        parts = [f"--reuse-worktree {previous['run_id']}"]
    else:
        parts = [f"--mode {previous['mode']}", f"--cwd {shlex.quote(previous['cwd'])}"]
    parts += [f"{flag} {shlex.quote(value)}" for flag, value in
              (("--provider", provider), ("--model", model), ("--effort", effort)) if value]
    return " ".join(["relay.py run", *parts, "--brief -"])


def session_model(previous):
    """The (provider, model) mca continues an earlier run's session on, or None if no record says.

    mca reports the model that answered last. After a --fallback-model switch that is the fallback,
    but a resume or fork goes back to the model the session began with.
    """
    mca, target = (previous or {}).get("mca") or {}, (previous or {}).get("target") or {}
    fallback = mca.get("fallback") or {}
    for provider, model in ((fallback.get("from_provider"), fallback.get("from_model")),
                            (mca.get("provider"), mca.get("model")),
                            (target.get("provider"), target.get("id"))):
        if provider and model:
            return provider, model
    return None


def same_model(info, target, session):
    """Whether a resolved target is the (provider, model) a session used, whatever name either goes by."""
    if not session:
        return False
    provider, model = session
    try:
        model = resolve_model(info, provider, model, exact=True)["id"]
    except Fail:
        pass  # the provider has left the config
    return (target["provider"], target["id"]) == (provider, model)


def unchanged_fork_target(request, info, previous):
    """The model a fork without --provider or --model stays on, or None if no record says.

    mca ignores --effort on a fork unless a provider or model comes with it, so a fork that changes
    the effort names the session's own. The alias goes first: mca refuses `--provider openrouter` with
    an id such as `deepseek/x` when a configured provider `deepseek` has an alias `x`.
    """
    effort = request["overrides"].get("effort")
    named = request["provider"] or request["model"]
    session = session_model(previous)
    if session and (effort or not named):
        target = resolve_model(info, *session, exact=True)
    else:
        target = resolve_model(info, request["provider"], request["model"]) if named else None
    if effort:
        if not target:
            raise Fail("the relay has no record of this session's model, and mca ignores --effort on a fork that "
                       "doesn't name one; add --model with the model the session uses (and --provider if needed)")
        request["provider"], request["model"] = target["provider"], target["alias"] or target["id"]
    return target


def session_context(session_id):
    """Tokens in a session's context after its newest run that reported them, or None.

    Looked up by session, because a later --resume may have grown it since the run being forked.
    """
    for record in all_records():
        mca = record.get("mca") or {}
        tokens = (mca.get("context") or {}).get("tokens")
        if mca.get("session_id") == session_id and type(tokens) in (int, float) and tokens > 0:
            return int(tokens)
    return None


def check_fork(request, target, info, previous, allow_large):
    """Refuse to hand a large conversation to another model, which has none of it cached. Returns notes."""
    asked = request["overrides"]
    if not (asked.get("provider") or asked.get("model")):
        return []  # a fork keeps the session's provider and model unless told otherwise
    mca = (previous or {}).get("mca") or {}
    # A fallback model has read the conversation too, so either counts as the session's.
    if allow_large or any(same_model(info, target, session) for session in
                          (session_model(previous), (mca.get("provider"), mca.get("model")))):
        return []
    tokens = session_context(request["resume_from"]["session_id"])
    if tokens is None:
        return ["The earlier session's context size is unknown, so the large-fork check was skipped. "
                "The new model reads that whole conversation uncached."]
    if tokens <= LARGE_FORK_TOKENS:
        return []
    model = target["alias"] or target["id"]
    command = fresh_command(previous, target["provider"], model, asked.get("effort"))
    raise Fail(f"--fork would send the earlier conversation, about {tokens:,} tokens, to {target['provider']}/{model}, "
               "which reads all of it uncached at full input price before it starts. Start a fresh session instead, "
               f"with a self-contained brief and the --allow patterns and limits it needs: `{command}`. "
               "Only if the new model really needs the old conversation, add --allow-large-fork.")
