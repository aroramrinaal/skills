"""The permission boundary: which tools a worker gets, which bash commands it may and may never run, and
which variables never reach it. Review changes here with care."""

from __future__ import annotations

import re

from .errors import Fail


REVIEW_TOOLS = ["read", "grep", "git_status", "bash"]
IMPLEMENT_TOOLS = ["read", "grep", "git_status", "write", "edit", "bash"]
WEB_TOOLS = ["web_search", "web_fetch"]

# Tools that act outside the working folder (publishing, pushing, GitHub writes) or load other
# skills, mca-crew included. A worker never gets them, whatever the mode.
NEVER_TOOLS = ["publish", "git_sync", "github", "github_write", "skill"]

# mca matches `git log *` against `git log` too, and checks every chained or piped segment.
GIT_READ_ALLOW = ["git diff *", "git log *", "git show *", "git status *", "git blame *",
                  "git rev-parse *", "git ls-files *", "git grep *"]

BASIC_ALLOW = ["ls *", "pwd"]

# Deny beats allow, so these hold against any --allow, and mca also checks each segment with
# leading `VAR=val`, `env`, `command`, `exec`, `nohup` and `time` stripped. `git -C`/`git -c`
# would otherwise slip a state change past `git commit *`; `--output` writes a file from a
# read-only command.
BUILT_IN_DENY = [
    "git commit *", "git push *", "git reset *", "git rebase *", "git merge *", "git cherry-pick *",
    "git revert *", "git checkout *", "git switch *", "git restore *", "git stash *", "git worktree *",
    "git update-ref *", "git branch -d *", "git branch -D *", "git branch -m *", "git branch -M *",
    "git branch --delete *", "git branch --move *", "git tag *", "git clean *", "git am *",
    "git apply *", "git pull *", "git fetch *", "git config *", "git remote *", "git submodule *",
    "git gc *", "git -C *", "git -c *", "git --git-dir*", "git --work-tree*", "git *--output*",
    "gh pr create *", "gh pr merge *", "gh pr close *", "gh pr comment *", "gh pr review *", "gh pr edit *",
    "gh pr ready *", "gh issue create *", "gh issue close *", "gh issue comment *", "gh issue edit *",
    "gh repo *", "gh release *", "gh api *", "gh workflow *", "gh secret *", "gh auth *", "sudo *",
]

# Variables a host hands its own commands to control the host itself. mca never needs them.
HOST_CONTROL_VARIABLES = ("ANTIGRAVITY_CSRF_TOKEN", "ANTIGRAVITY_LS_ADDRESS", "CLAUDECODE")

HOST_CONTROL_PREFIXES = ("CLAUDE_CODE_",)

# The worker is its own top-level mca session: an outer mca's session variables must not leak
# into it, and Claude-compatible output or a disabled session would break the relay's contract.
MCA_VARIABLES_DROPPED = ("MCA_SESSION_ID", "MCA_SESSION_FILE", "MCA_NO_SESSION", "MCA_CLAUDE_COMPAT")

COMMAND_PREFIX_RE = re.compile(r"[A-Za-z0-9_./-]+(?:\s|$)")


# Interpreters and shells that run arbitrary code when allowed with nothing but a wildcard after them.
OPEN_ENDED = frozenset({"sh", "bash", "zsh", "fish", "dash", "python", "python3", "node", "deno", "bun", "ruby",
                        "perl", "php", "env", "xargs", "eval", "exec", "sudo", "npx", "uv", "uvx", "pipx"})


def normalize_rule(rule, flag):
    """A bash glob for --bash-allow/--bash-deny. `Bash(pytest *)` is accepted as `pytest *`."""
    text = rule.strip()
    match = re.fullmatch(r"Bash\((.*)\)", text, re.S)
    if match:
        text = match.group(1).strip()
    elif re.fullmatch(r"(?:WebFetch|WebSearch)(?:\(.*\))?", text, re.S):
        raise Fail(f"{flag} takes bash command patterns; use --web for web search and fetch")
    if any(c in text for c in ("\n", "\r", "\0")):
        raise Fail(f"{flag} {rule!r} must be one line")
    # Require a literal command prefix: no wildcard-only or wildcard-first patterns.
    if not COMMAND_PREFIX_RE.match(text):
        raise Fail(f"{flag} {rule!r} needs a literal command prefix, e.g. \"pytest *\"")
    # `python3 *` or `bash *` would let the worker run anything; an allow names the check itself.
    head, _, rest = text.partition(" ")
    if flag == "--allow" and head.rsplit("/", 1)[-1] in OPEN_ENDED and rest.strip(" *") == "":
        raise Fail(f"--allow {rule!r} would let mca run any code; allow the check itself, "
                   f"e.g. \"{head} -m pytest *\" or \"{head} -m unittest *\"" if head.startswith("python")
                   else f"--allow {rule!r} would let mca run any code; allow the check itself, e.g. \"npm test *\"")
    return text
