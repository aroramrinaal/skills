---
name: claude-crew
description: >-
  Hands a bounded code review, investigation, or implementation task to a local Claude Code session
  running headless (`claude -p`) under a restricted permission profile, then verifies the result before
  reporting. Implementation runs happen in a separate git worktree on a `crew/<name>` branch, and every
  run leaves a record that keeps Claude's claims apart from your own checks. Use when the user asks to
  delegate work to Claude or Claude Code, wants Claude's review or a second opinion on changes, or wants
  Claude to implement a change in a worktree while you check it. Do NOT use when you are Claude Code
  yourself, or for work the user wants you to do directly.
license: MIT
compatibility: For Codex, Antigravity, Gemini CLI, OpenCode, mca, or any Agent Skills host with a shell tool, on macOS or Linux. Requires an authenticated Claude Code CLI 2.1.259+, Python 3.9+, git and ps. Relay commands need network and Claude credential access, which sandboxed hosts must grant.
metadata:
  author: aroramrinaal
  version: "0.1.0"
---

# Claude Crew

You stay in charge. Claude Code is a worker with its own context and tool loop. You scope the task, Claude does it, and you check the result. Claude's report is a claim. Only your own checks confirm it.

`<skill-dir>` is this `SKILL.md` file's directory. Use its absolute path in every command. Every Claude call goes through `<skill-dir>/scripts/relay.py`. Don't build `claude` commands yourself.

If you are Claude Code, stop here: use your own subagents or worktrees instead.

## Setup, once per chat

1. Read the section for your agent in [references/hosts.md](references/hosts.md): how to run commands outside your sandbox, and how long one command may run.
2. Run `python3 "<skill-dir>/scripts/relay.py" preflight`. It checks the Claude CLI's version and flags, sign-in, process inspection and the state folder (`~/.claude-crew`) without calling a model. If `ok` is false, fix what `notes` reports. Never fall back to a weaker permission profile.

Run every relay command on its own (not chained with `&&` to other steps) and outside the sandbox, as the hosts reference describes: Claude needs network access and its stored credentials, and the relay writes to `~/.claude-crew` and `~/.claude`. Ask for that access only for relay commands.

## Modes

| Mode | Use it for | Claude can | Where |
|---|---|---|---|
| `review` | Reviews, bug hunts, questions about the code | Read files, run read-only git commands | `--cwd` folder. No edits. |
| `implement` | A focused change with clear acceptance criteria | Also edit files and run the commands you `--allow` | A new git worktree on branch `crew/<name>` |

Start with `review` unless the user wants Claude to write code. Delegate substantial, self-contained tasks. A small fix is faster to do yourself.

## 1. Write the brief

Claude sees none of this conversation. Follow [references/task-contract.md](references/task-contract.md): goal, context, scope, acceptance criteria, checks, limits. Restricted mode does not load `CLAUDE.md`, `AGENTS.md`, `GEMINI.md` or Claude settings automatically. Put the rules that apply in the brief, or name the instruction files for Claude to read.

## 2. Pick a model and effort

The user's choice wins. Otherwise:

| Task | `--model` | `--effort` |
|---|---|---|
| Lookups, summaries, mechanical edits | `haiku` | leave out |
| Most reviews and implementation | `sonnet` | `medium` or `high` |
| Hard debugging, security, architecture | `opus` | `high` or `xhigh` |

Leaving both out uses Claude Code's defaults; user settings are not loaded. Use `fable` only when the user picks it and knows headless requests may bill usage credits. Don't raise the model or effort because a command was denied or a test failed. Fix the brief or the `--allow` rules instead.

## 3. Start the run

Always pass `--cwd` with the project's absolute path: some hosts run commands from the skill folder. Start runs in the background, because a run takes minutes and most shell tools stop a command long before that:

```bash
python3 "<skill-dir>/scripts/relay.py" run --background --mode review --cwd "<repo>" --model sonnet --effort high --brief - <<'EOF'
<brief>
EOF
```

```bash
python3 "<skill-dir>/scripts/relay.py" run --background --mode implement --cwd "<repo>" --worktree <short-name> \
  --allow "Bash(npm test *)" --brief - <<'EOF'
<brief>
EOF
```

If your shell can't take a heredoc, write the brief to a file and pass `--brief <path>`.

- `--allow RULE` (repeatable) lets Claude run a command without asking, for example `"Bash(pytest *)"`. Add one for every check in the brief. Broad forms such as `Bash` and `Bash(*)` are refused. Rules match the literal command: `Bash(pytest *)` covers `pytest -q` but not `python -m pytest` or `cd app && pytest`, so write each check in the brief exactly as allowed. State-changing git commands (`commit`, `push`, `reset`, `checkout`, `-C`, ...) stay denied whatever you allow.
- `--sandbox` also runs Claude's Bash commands in Claude Code's OS sandbox: writes only inside the working folder, network only to allowed domains. Use it when the checks don't need the network or files elsewhere. The run fails if the sandbox is unavailable (Linux needs bubblewrap). Without it, permissions are tool rules, not an OS sandbox; allow only commands that fit the mode and scope.
- Claude's commands run with API keys, tokens and passwords removed from their environment. If a check needs one (a database URL, a registry token), pass `--no-scrub-env` and say why in your report.
- `--fallback-model sonnet,haiku` names models to try when the chosen one is overloaded.
- `--max-turns` (default 50), `--max-budget-usd` and `--timeout` (seconds, default 1800) limit each invocation. The budget is a client-side estimate, not a billing ceiling, and applies per invocation, not per task.
- `--base REF` starts the worktree from another commit (default `HEAD`). The user's uncommitted changes are not in the worktree.

Then wait with `python3 "<skill-dir>/scripts/relay.py" status <run_id> --wait <seconds>`, repeating until `status` is no longer `queued` or `running`. Keep `--wait` under your shell tool's limit (see the hosts reference). `relay.py cancel <run_id>` stops the run's whole process group. Without `--background` the command blocks until Claude finishes; use that only if your shell can wait `--timeout` seconds plus a minute.

## 4. Read the run record

Every command prints JSON; the record is saved as `~/.claude-crew/runs/<run_id>/run.json`. The task contract lists every field. The important ones:

- `status`: `completed` means Claude exited successfully with a valid report. It doesn't say the task is done. `error`, `timed_out`, `interrupted` and `claude_unavailable` are failures. `queued`, `running` and `stopping` are still active. `orphaned` means the stop could not be confirmed: inspect the recorded process group, and don't verify or resume the run.
- `claimed`: Claude's report: `status`, `summary`, `findings`, `changed_files`, `checks`, `open_issues`.
- `observed`: what the relay saw in git: `changed_files`, `commits`, `read_only_violation`.
- `claude.session_id` is the Claude Code session. `claude.permission_denials` lists commands Claude tried and wasn't allowed to run. `claude.api_error_status` (for example 429 or 529) explains API failures.
- `notes` flags anything you should pass on, such as `ANTHROPIC_API_KEY` being set, which bills runs to that key instead of the user's Claude subscription.

## 5. Verify, then record it

- Review: check each finding against the code. Drop what you can't confirm.
- Implement: read the full diff (`git -C <worktree> diff <base>` plus untracked files), compare `observed.changed_files` with `claimed.changed_files`, and rerun the acceptance checks in the worktree yourself.
- Tell the user if `observed.read_only_violation` is true or `observed.commits` isn't empty. A null tripwire result means coverage is incomplete, so inspect independently. Ignored paths and changes outside the repo are not covered.

```bash
python3 "<skill-dir>/scripts/relay.py" verify <run_id> --verdict confirmed --check "passed=npm test" --note "<one line>"
```

Verdicts are `confirmed`, `partial` and `rejected`. The relay stores yours apart from Claude's claim.

## Follow-ups

`relay.py run --resume <run_id> --background --brief -` continues the same Claude session, folder and mode. Model, effort, limits and `--allow` rules are inherited; explicit options override them, new `--allow` rules add to the inherited ones, and `--clear-allow` drops them first. Send only what changed. `--fork` branches the conversation once the owning run has stopped; it reuses the same checkout, so it is not a parallel worker. A session or worktree can belong to only one active run.

`relay.py list` shows recent runs with their session ids; `list --current` shows only runs from this chat. The user can open any session with `claude --resume <session_id>` from the run's folder; it is listed there as `claude-crew <mode> <run_id>`.

## Report to the user

Say which mode and model ran, what Claude claimed, what you verified and how, and what's still open. Keep "Claude says" apart from "I confirmed". For implement runs, give the worktree path and branch.

## Rules

- Don't commit, push, merge or remove the worktree unless the user asks.
- Never broaden permissions to get past a denial. If Claude needs a command, rerun with a specific `--allow` rule, and only for commands the task needs.
- One task per run.
