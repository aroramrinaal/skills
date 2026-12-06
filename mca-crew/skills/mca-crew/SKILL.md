---
name: mca-crew
description: >-
  Hands a bounded code review, investigation, or implementation task to a local Minimal Coding Agent
  (mca) session running headless (`mca run`) on any provider and model the user's mca config offers
  (OpenRouter, DeepSeek, Fireworks and others), under a scoped permission profile, then verifies the
  result before reporting. Implementation runs happen in a separate git worktree on a `crew/<name>`
  branch, and every run leaves a record that keeps mca's claims apart from your own checks. Use when the
  user asks to delegate work to mca or Minimal Coding Agent, wants a cheaper or different model to review,
  scout, or implement a bounded task, wants a second opinion from another model family, or wants mca to
  implement a change in a worktree while you check it. Do NOT use for work the user wants you to do
  directly, for small edits faster to do yourself, or, when you are mca, unless the user explicitly asks
  you to delegate.
license: MIT
compatibility: For Claude Code, Codex, Antigravity, Gemini CLI, OpenCode, Cursor, Pi, mca, or any Agent Skills host with a shell tool, on macOS or Linux. Requires mca with headless schema 1 (mca info --json), a provider API key in the environment, Python 3.10+, git and ps. Relay commands need network and access to mca's config and sessions, which sandboxed hosts must grant.
metadata:
  author: aroramrinaal
  version: "0.1.0"
---

# MCA Crew

You stay in charge. mca is a worker with its own context, model and tool loop. You scope the task, mca does it, and you check the result. mca's report is a claim. Only your own checks confirm it.

`<skill-dir>` is this `SKILL.md` file's directory. Use its absolute path in every command. Every mca call goes through `<skill-dir>/scripts/relay.py`. Don't build `mca run` commands yourself.

If you are mca yourself, use this skill only when the user explicitly asks you to hand work to another mca session. Workers can't start workers of their own: the relay refuses a second hop.

## Setup, once per chat

1. Read the section for your agent in [references/hosts.md](references/hosts.md): how to run commands outside your sandbox, and how long one command may run.
2. Run `python3 "<skill-dir>/scripts/relay.py" preflight`. It reads `mca info --json` (no model call, no network) and checks mca's headless features, which providers have API keys, the OS sandbox, process inspection and the state folder (`~/.mca-crew`). If `ok` is false, report what `notes` says. Never fall back to a weaker permission profile.
3. When the user hasn't named a model, run `python3 "<skill-dir>/scripts/relay.py" models --ready-only` to see the providers, model aliases and effort levels you can use.

Run every relay command on its own (not chained with `&&` to other steps) and outside the sandbox, as the hosts reference describes: mca needs network access, its config and the provider keys in your environment, and the relay writes to `~/.mca-crew` and mca's session folder. Ask for that access only for relay commands.

## Modes

| Mode | Use it for | mca can | Where |
|---|---|---|---|
| `review` | Reviews, bug hunts, questions about the code | Read files, run read-only git commands and the commands you `--allow` (Plan mode: file writes and write redirections are blocked) | `--cwd` folder. No edits. |
| `implement` | A focused change with clear acceptance criteria | Also write and edit files, and run the commands you `--allow` | A new git worktree on branch `crew/<name>` |

Start with `review` unless the user wants mca to write code. Delegate substantial, self-contained tasks. A small fix is faster to do yourself.

## 1. Write the brief

mca sees none of this conversation. Follow [references/task-contract.md](references/task-contract.md): goal, context, scope, acceptance criteria, checks, limits. Runs are bare: mca does not load `AGENTS.md`, `CLAUDE.md`, `GEMINI.md` or skills automatically. Put the rules that apply in the brief, or name the instruction files for mca to read. `--attach PATH` (a file, folder, glob, or `path#10-40`) adds files to the brief; `--image PATH` adds a screenshot for models with vision.

## 2. Pick a provider, model and effort

The user's choice wins: `--provider <id>`, `--model <alias | provider/alias | provider's model id>`, `--effort <level>`. Otherwise read `models --ready-only` and match the task:

| Task | Pick |
|---|---|
| Lookups, summaries, mechanical edits, parallel scouts | A fast "flash"-tier model, effort `low` or its default |
| Most reviews and multi-file implementation | A mid or strong model, effort `medium` or `high` where offered |
| Hard debugging, security, architecture | The strongest reasoning model there, effort `high` or above |

Leaving `--provider` and `--model` out uses mca's default (shown by `preflight`). Use only an effort listed in that model's `efforts`; the relay refuses others before anything runs. A model id the config doesn't list is passed to the provider as is (OpenRouter takes any id). Don't raise the model or effort because a command was denied or a test failed. Fix the brief or the `--allow` patterns instead.

## 3. Start the run

Always pass `--cwd` with the project's absolute path: some hosts run commands from the skill folder. Start runs in the background, because a run takes minutes and most shell tools stop a command long before that:

```bash
python3 "<skill-dir>/scripts/relay.py" run --background --mode review --cwd "<repo>" --model <alias> --brief - <<'EOF'
<brief>
EOF
```

```bash
python3 "<skill-dir>/scripts/relay.py" run --background --mode implement --cwd "<repo>" --worktree <short-name> \
  --allow "npm test *" --sandbox --brief - <<'EOF'
<brief>
EOF
```

If your shell can't take a heredoc, write the brief to a file and pass `--brief <path>`.

- `--allow PATTERN` (repeatable) lets mca run matching bash commands, for example `"pytest *"` (`"Bash(pytest *)"` also works). Add one for every check in the brief. `*` matches anything, and `pytest *` also covers bare `pytest`. Every part of a chained or piped command must match, and leading `VAR=value` assignments are not stripped, so write each check in the brief exactly as allowed. Wildcard-only patterns are refused. State-changing git commands (`commit`, `push`, `reset`, `checkout`, `-C`, ...) and GitHub writes stay denied whatever you allow; `--deny PATTERN` adds more.
- `--sandbox` runs mca's bash in the OS sandbox (Seatbelt on macOS, bubblewrap on Linux): no network, writes only in the working folder and `--add-dir` folders, credential folders under `$HOME` unreadable. Use it whenever the checks don't need the network. The run is refused if no sandbox is available.
- mca's bash commands run with API keys, tokens and passwords removed from their environment. If a check needs one, pass `--no-scrub-env` and say why in your report.
- `--web` offers web search and fetch. `--fallback-model MODEL` switches once on a provider outage. `--openrouter-provider HOSTS` pins OpenRouter's upstream hosts.
- Limits per invocation: `--max-turns` (default 40), `--max-tool-calls` (80), `--max-cost` (in the provider's currency), `--timeout` (seconds, default 1800). `--max-duration` defaults to the timeout minus a margin, so a slow run still ends with a report. `--compact-at` (default 75% of the context window) keeps long runs inside it. `--bash-timeout-max` (300) lets one check run longer than 60 s.
- `--base REF` starts the worktree from another commit (default `HEAD`). The user's uncommitted changes are not in the worktree.

Then wait with `python3 "<skill-dir>/scripts/relay.py" status <run_id> --wait <seconds>`, repeating until `status` is no longer `queued` or `running`. Keep `--wait` under your shell tool's limit (see the hosts reference). `relay.py cancel <run_id>` stops the run: mca gets SIGTERM first, saves the session, then the whole process group is stopped.

## 4. Read the run record

Every command prints JSON; the record is saved as `~/.mca-crew/runs/<run_id>/run.json`. The task contract lists every field. The important ones:

- `status`: `completed` means mca ended normally with a valid report. It doesn't say the task is done. `error`, `timed_out`, `interrupted`, `mca_unavailable` are failures. `queued`, `running` and `stopping` are still active. `orphaned` means the stop could not be confirmed: don't verify or resume it.
- `claimed`: mca's report: `status`, `summary`, `findings`, `changed_files`, `checks`, `open_issues`.
- `observed`: what the relay saw in git: `changed_files`, `commits`, `read_only_violation`; `mca_changes` is mca's own view of the diff.
- `mca`: `session_id`, the `provider`, `model` and `effort` that ran, `stop_reason`, `permission_denials` (commands it tried and wasn't allowed), `cost` (`run`, `session` and `currency`), `fallback`, `upstreams`. A `stop_reason` of `max_turns`, `max_tool_calls`, `max_cost` or `max_duration` with `completed` means a limit cut the work short; `notes` says so.
- `evidence`: mca's own ledger of what ran and what was read, checked against the report. `evidence.checks` gives each claimed check a verdict: `consistent`, `contradicted` (the exit code says otherwise), `never_ran` or `unknown`. `evidence.citations` says whether each cited `file:line` was among the lines mca read (`read`, `line_not_read`, `file_not_read`). `notes` repeats any disagreement. It is null when the installed mca has no ledger.
- `files.patch`: the diff mca reported, saved as `mca.patch`; `files.activity` the full ledger.

## 5. Verify, then record it

- Start with `evidence`: a `contradicted` or `never_ran` check means the report is wrong about it, and an unread citation needs checking first. `consistent` is mca's record, not yours: still rerun what matters.
- Review: check each finding against the code. Drop what you can't confirm.
- Implement: read the full diff (`git -C <worktree> diff <base>` plus untracked files), compare `observed.changed_files` with `claimed.changed_files`, and rerun the acceptance checks in the worktree yourself.
- Tell the user if `observed.read_only_violation` is true or `observed.commits` isn't empty. A null tripwire result means coverage is incomplete, so inspect independently.

```bash
python3 "<skill-dir>/scripts/relay.py" verify <run_id> --verdict confirmed --check "passed=npm test" --note "<one line>"
```

Verdicts are `confirmed`, `partial` and `rejected`. The relay stores yours apart from mca's claim.

## Follow-ups

`relay.py run --resume <run_id> --background --brief -` continues the same mca session, folder and mode. mca keeps a session's provider, model and effort: to change any of them, add `--fork`, which continues a copy under a new session id. Limits, `--allow`/`--deny` patterns, `--sandbox` and `--web` are inherited; explicit options override them, new patterns add to the inherited ones, and `--clear-allow` / `--clear-deny` drop them first. Send only what changed. A session or worktree belongs to one active run at a time.

`relay.py list` shows recent runs; `list --current` only this chat's. The user can open any worker session with `mca -r <session_id>`; it is titled `mca-crew <mode> <run_id>`.

## Report to the user

Say which mode, provider and model ran, what it cost (with currency), what mca claimed, what you verified and how, and what's still open. Keep "mca says" apart from "I confirmed". For implement runs, give the worktree path and branch.

## Rules

- Don't commit, push, merge or remove the worktree unless the user asks.
- Never broaden permissions to get past a denial. If mca needs a command, rerun with a specific `--allow` pattern, and only for commands the task needs.
- One task per run.
