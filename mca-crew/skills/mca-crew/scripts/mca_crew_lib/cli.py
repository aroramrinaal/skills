"""Argument parsing and the entry point."""

from __future__ import annotations

import argparse
import subprocess

from .constants import MODES, VERDICTS
from .errors import Fail
from .util import emit
from .execution import cmd_exec
from .preflight import cmd_models, cmd_preflight
from .run import cmd_run
from .messages import cmd_messages
from .commands import cmd_cancel, cmd_list, cmd_status, cmd_verify, cmd_worker


def build_parser():
    parser = argparse.ArgumentParser(
        prog="relay.py",
        description="Run bounded tasks in a local headless mca session for another coding agent.",
        epilog="Commands print JSON on stdout (argument errors print usage on stderr). Exit codes: "
               "0 success, 1 run or environment failure, 2 usage error, 127 mca not found.")
    sub = parser.add_subparsers(dest="command", required=True)

    preflight = sub.add_parser("preflight", help="check mca, its headless features, provider keys and state without a model call")
    preflight.add_argument("--config", help="mca deployment config (default: MCA_CREW_CONFIG, then mca's own)")

    models = sub.add_parser("models", help="list providers, model aliases, effort levels and whether keys are set")
    models.add_argument("--provider", help="only this provider")
    models.add_argument("--ready-only", action="store_true", help="only providers whose API key is set")
    models.add_argument("--config", help="mca deployment config")
    models.add_argument("--full", action="store_true", help="one row per model with ids, vision and context window")

    run = sub.add_parser("run", help="start a review or implement run")
    run.add_argument("--mode", choices=MODES,
                     help="scout: read-only exploration or research (default); review: read-only bug hunt; "
                          "implement: edits in a worktree (default with --worktree or --reuse-worktree)")
    run.add_argument("--brief", required=True, help="path to the brief, or - to read it from stdin")
    run.add_argument("--host", metavar="ID",
                     help="the agent you are running in, e.g. claude-code or codex; used when its environment "
                          "doesn't settle it (MCA_CREW_HOST overrides both)")
    run.add_argument("--name", metavar="TEXT",
                     help="2-4 words on the task, shown in the mca session's title (default: the worktree's name, "
                          "or the earlier run's name on resume)")
    run.add_argument("--cwd", help="folder to work in (default: the current folder)")
    run.add_argument("--worktree", metavar="NAME", help="implement: create a git worktree on branch crew/NAME")
    run.add_argument("--base", metavar="REF", help="implement: commit the worktree starts from (default: HEAD)")
    run.add_argument("--reuse-worktree", metavar="RUN",
                     help="implement: start a fresh mca session in an earlier implement run's worktree, keeping its "
                          "uncommitted changes (for a different model; inherits no options)")
    run.add_argument("--provider", help="mca provider id, e.g. openrouter (default: mca's default; see `models`)")
    run.add_argument("--model", help="model alias, provider/alias, or the provider's model id")
    run.add_argument("--effort", help="reasoning effort, one of the model's levels (see `models`)")
    run.add_argument("--fallback-model", metavar="MODEL", help="model to fall back to once on a provider availability error")
    run.add_argument("--openrouter-provider", metavar="HOSTS", help="pin OpenRouter to these upstream hosts, in order")
    run.add_argument("--config", help="mca deployment config (default: MCA_CREW_CONFIG, then mca's own)")
    run.add_argument("--allow", action="append", default=None, metavar="PATTERN",
                     help="bash command pattern mca may run, e.g. 'pytest *' (repeatable; 'Bash(pytest *)' also works)")
    run.add_argument("--clear-allow", action="store_true", help="discard inherited --allow patterns before adding new ones")
    run.add_argument("--deny", action="append", default=None, metavar="PATTERN",
                     help="extra bash pattern to deny, on top of the built-in denials (repeatable)")
    run.add_argument("--clear-deny", action="store_true", help="discard inherited --deny patterns (built-in denials stay)")
    run.add_argument("--add-dir", action="append", default=None, metavar="DIR",
                     help="another folder mca may read and write (repeatable; inherited on resume)")
    run.add_argument("--clear-add-dir", action="store_true", help="discard inherited --add-dir folders")
    run.add_argument("--deny-read", action="append", default=None, metavar="PATH",
                     help="hide a workspace path from the worker, e.g. a verifier's tests (repeatable; needs --sandbox; "
                          "inherited on resume)")
    run.add_argument("--write-scope", action="append", default=None, metavar="PATH",
                     help="the only workspace paths the worker may change (repeatable; needs --sandbox; "
                          "inherited on resume)")
    run.add_argument("--attach", action="append", default=None, metavar="PATH",
                     help="attach a file, folder or glob to this invocation's brief (path#10-40 for lines)")
    run.add_argument("--image", action="append", default=None, metavar="PATH", help="attach an image to this invocation")
    run.add_argument("--web", action=argparse.BooleanOptionalAction, default=None,
                     help="offer web_search and web_fetch (default: off; inherited on resume)")
    run.add_argument("--sandbox", action=argparse.BooleanOptionalAction, default=None,
                     help="run mca's bash in an OS sandbox: no network, writes only in the workspace (inherited on resume)")
    run.add_argument("--scrub-env", action=argparse.BooleanOptionalAction, default=None,
                     help="strip API keys, tokens and passwords from mca's bash commands "
                          "(default: on; --no-scrub-env for checks that need them; inherited on resume)")
    run.add_argument("--max-turns", type=int, default=None, help="model requests per invocation (default 40)")
    run.add_argument("--max-tool-calls", type=int, default=None, help="tool calls per invocation (default 80)")
    run.add_argument("--max-cost", type=float, default=None, help="spend per invocation, in the provider's currency")
    run.add_argument("--max-duration", default=None, metavar="TIME",
                     help="90s, 30m or 1h: then mca answers without tools (default: --timeout minus a margin)")
    run.add_argument("--timeout", type=int, default=None, help="seconds before the relay stops mca (default: 1800)")
    run.add_argument("--bash-timeout", type=int, default=None, help="seconds one bash command may run (default 60)")
    run.add_argument("--bash-timeout-max", type=int, default=None,
                     help="longest timeout a bash call may ask for, for slow test suites (default 300)")
    run.add_argument("--compact-at", default=None, metavar="PERCENT|TOKENS|off",
                     help="compact the conversation at this share of the window or token count "
                          "(default: 120k tokens or 75%% of the window, whichever is lower; inherited on resume)")
    run.add_argument("--resume", metavar="RUN_OR_SESSION", help="send the brief as a follow-up in an earlier run's mca session")
    run.add_argument("--fork", action="store_true",
                     help="with --resume: continue a copy of the session, on another effort or model; a new model "
                          "rereads the whole conversation, so prefer --reuse-worktree or a new run")
    run.add_argument("--allow-large-fork", action="store_true",
                     help="with --fork: hand a large conversation to a different model anyway")
    run.add_argument("--background", action="store_true", help="return at once and poll with `status RUN --wait SECONDS`")
    run.add_argument("--wait", type=int, default=None, metavar="SECONDS",
                     help="run in the background and wait up to SECONDS for it here; poll with `status` if it isn't done")
    run.add_argument("--full", action="store_true", help="print the whole run record instead of the short view")

    status = sub.add_parser("status", help="print one or more runs (short view; --full for the record)")
    status.add_argument("runs", nargs="+", metavar="RUN", help="run ids or mca session ids")
    status.add_argument("--wait", type=int, default=0, metavar="SECONDS", help="wait up to SECONDS for all of them to finish")
    status.add_argument("--full", action="store_true", help="print whole run records")

    messages = sub.add_parser("messages", help="list an mca session's prompts and final responses, or print some by number")
    messages.add_argument("ref", metavar="RUN_OR_SESSION", help="a run id (its whole session) or any mca session id")
    messages.add_argument("which", nargs="?", metavar="WHICH",
                          help="5, last, last-1, 2..4, 3..last, 1,5 or all; odd numbers are prompts, even ones final "
                               "responses (default: an outline with previews)")

    listing = sub.add_parser("list", help="list recent runs, newest first")
    listing.add_argument("--limit", type=int, default=20)
    listing.add_argument("--current", dest="current", action="store_true",
                         help="only runs started from the calling agent's current chat")
    listing.add_argument("--host", metavar="ID", help="with --current: the agent you are running in, as for `run`")

    verify = sub.add_parser("verify", help="record the calling agent's verification, kept apart from mca's claim")
    verify.add_argument("run", help="run id or mca session id")
    verify.add_argument("--verdict", required=True, choices=VERDICTS)
    verify.add_argument("--check", action="append", default=[], metavar="RESULT=COMMAND",
                        help="a check the calling agent ran, e.g. 'passed=npm test' (repeatable)")
    verify.add_argument("--note", help="one line on what was confirmed or what's wrong")
    verify.add_argument("--full", action="store_true", help="print the whole run record")

    cancel = sub.add_parser("cancel", help="stop a running run")
    cancel.add_argument("run", help="run id or mca session id")
    cancel.add_argument("--full", action="store_true", help="print the whole run record")

    worker = sub.add_parser("_worker")  # internal: runs a --background run
    worker.add_argument("run_id")
    child = sub.add_parser("_exec")  # internal gated exec, before any model can run
    child.add_argument("run_id")
    return parser


COMMANDS = {
    "preflight": cmd_preflight,
    "models": cmd_models,
    "run": cmd_run,
    "status": cmd_status,
    "messages": cmd_messages,
    "list": cmd_list,
    "verify": cmd_verify,
    "cancel": cmd_cancel,
    "_worker": cmd_worker,
    "_exec": cmd_exec,
}


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except Fail as exc:
        return emit({"status": exc.status, "error": str(exc)}, exc.code)
    except (OSError, subprocess.SubprocessError) as exc:
        return emit({"status": "error", "error": str(exc)}, 1)
