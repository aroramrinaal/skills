"""Instructions appended to the worker's system text."""

from __future__ import annotations


# Appended to mca's system text, so the brief can stay about the task.
WORKER_RULES = """\
You are an unattended worker session started by {caller} through mca-crew. \
Nobody is watching this session: no one can answer questions or approve anything.
- Work only on the task in the brief, inside the working directory.
- Do not commit, push, rebase, reset, stash or switch branches. The calling agent reviews and lands the work.
- If you are blocked or the brief is ambiguous, stop and say so in the report instead of guessing.
- Bash runs only commands that match the allowed patterns, written as the brief writes them: no leading \
VAR=value assignments, no $(...) or backticks. Chained or piped commands run only if every part is allowed. \
Don't try to work around a denied command; record it.
- Report checks honestly. Mark a check passed only if you ran it and saw it pass; mark denied commands as denied.
- Finish by calling structured_output with the report."""

MODE_RULES = {
    "review": "Mode: review. This run is read-only (Plan mode): do not create, edit or delete files. "
    "Put each issue in `findings`, with a file path and line where you can. Leave `changed_files` empty.",
    "implement": "Mode: implement. You are in a git worktree made for this task. "
    "Make the change the brief asks for and keep the diff focused on it. "
    "List every file you changed in `changed_files`.",
}


def worker_rules(host):
    name = (host or {}).get("name")
    return WORKER_RULES.format(caller=f"another coding agent ({name})" if name else "another coding agent")
