# Task contract

What you (the calling agent) send mca, what comes back, and how you check it.

## The brief

mca starts with none of your conversation. Write the brief for a capable engineer who just joined the project: the outcome first, then what they need to find their way.

| Section | What to write |
|---|---|
| Goal | The outcome, in one or two sentences. |
| Context | Repo and branch. Files and docs to read first, by path. Applicable `AGENTS.md`, `CLAUDE.md` or `GEMINI.md` rules; bare runs do not load them. What you already know or ruled out. |
| Scope | Paths to change (implement) or focus on (scout, review). What's off-limits. |
| Acceptance criteria | Statements you can check afterwards. |
| Checks | Exact commands, written as mca should run them. Each one needs a matching `--allow` pattern, or mca's attempt is denied: `npm test *` matches `npm test -- auth` and `npm test`, not `npx jest`, `cd web && npm test` (unless `cd *` is allowed too) or `CI=1 npm test`. |
| Limits | Anything the flags don't cover, for example "no new dependencies". |

```text
Goal: ...

Context:
- Repo: <path>, branch <name>
- Read first: <paths>
- Project rules: ...
- Known so far: ...

Scope:
- Change: <paths>        (review: "Focus on: <paths>")
- Don't touch: <paths or behavior>

Acceptance criteria:
- ...

Checks:
- <command>

Limits:
- ...
```

- One task per brief. Split bigger work into several runs; independent reviews can run in parallel.
- Name the files. "Fix the auth bug" sends mca searching. "`src/auth/session.py` drops the refresh token when the clock skews" doesn't.
- For a scout, say what to return: "each relevant file:line with one line on why; answer in the summary".
- For a review, say what to look for (correctness, security, one specific concern) and what to skip (style, known issues).
- For a long implement run, ask mca to keep `NOTES.md` in the worktree (goal, what it tried, next steps) and read it again after a compaction. Tell it not to list `NOTES.md` as a deliverable, or remove it before landing.
- For a follow-up on the same model (`--resume`), send only what changed. mca still has the first brief.
- For a different model in the same worktree (`--reuse-worktree`), write a full brief: the new worker sees the files, not the earlier brief or conversation. Say what the existing changes are for, what to improve and what to leave alone.

## mca's report

The relay passes a JSON schema with `--json-schema`, so mca's final answer is a `structured_output` call. Even a run that hits a turn, tool-call, cost or time limit ends with one. The relay stores it in `claimed`:

| Field | Meaning |
|---|---|
| `status` | `complete`, `partial` or `blocked`, in mca's view |
| `summary` | What mca did or found |
| `findings` | Review issues, or for a scout the relevant locations (`info`), each with `severity`, `title`, `file`, `line` and `detail` |
| `changed_files` | Files mca says it changed |
| `checks` | Commands mca ran, marked `passed`, `failed`, `not_run` or `denied` |
| `open_issues` | Anything left undone or uncertain |

## The run record

`run`, `status`, `verify` and `cancel` print a short view (`run_id`, `status`, `mode`, `model`, `elapsed_s`, `cost`, `cwd` or `worktree`, `claimed`, implement's `changed_files`, `stop_reason`, `flags`, `verdict`, `record`), with empty fields left out. `flags` gathers errors, permission denials, evidence disagreements, a read-only violation, commits and notes. `--full` prints the whole record, saved as `~/.mca-crew/runs/<run_id>/run.json`, next to the brief, the worker's instructions, the report schema, `command.json` (the exact `mca run` argv), mca's raw output and `mca.patch`.

`messages` prints the prompts and final responses of a run's whole mca session by number: [options.md](options.md#messages-read-a-workers-chat) has the selectors and fields.

| Field | Meaning |
|---|---|
| `name` | The task's short name, from `--name`, the resumed run or the worktree; null if none. Older records don't have it |
| `run_id`, `mode`, `cwd` | The run, its mode (`scout`, `review` or `implement`) and the folder mca worked in |
| `host` | The calling agent: `agent`, `name`, `session_id` (its chat id) and `detection` (`env:<variable>` or `flag:--host`). `also_detected` lists other agents whose variables were set |
| `status` | `completed` requires a normal end and a valid report. Terminal failures: `error`, `timed_out`, `interrupted`, `mca_unavailable`. Active/reserved: `queued`, `running`, `stopping`, `orphaned` (stop unconfirmed) |
| `worktree` | Implement runs: `repo`, `path`, `branch` and the `base` commit. `reused_from` is the run whose worktree this session took over with `--reuse-worktree`; it stays when that session is resumed |
| `request` | Effective provider, model, effort, limits, `allow`/`deny` patterns, `sandbox`, `scrub_env`, `web`, `add_dirs`, `resume_from`, `fork`, and explicit `overrides`. Omitted options inherit on resume, not with `--reuse-worktree`. `resume_from` is only for a continued or forked session. `compact_at` is the limit passed to mca, and `compact_at_auto` is true when the relay chose it |
| `target` | What the relay resolved `--provider`/`--model` to in mca's config: `provider`, `alias`, `id`, `known`, `currency` |
| `mca` | `session_id` and `session_file`; `exit_code` and `stop_reason`; the `provider`, `model`, `effort`, `upstream`/`upstreams` that served it; `fallback` when `--fallback-model` took over; `turns`, `tool_calls`, `duration_ms`, `usage`, `compactions`, `context`; `cost` (`run` for this invocation, `session` for the whole session, `currency`, `complete`); `permission_denials` (`tool`, `input`, `rule`, `reason`); `result_error`; `answer` (only when there was no report) |
| `claimed` | mca's report (above), or `null` if it didn't return a valid one |
| `report_error` | Why the report is missing or invalid |
| `observed` | What the relay saw in git: `changed_files`, `commits` added, and for review runs `read_only_violation`, `head_before`/`head_after`, `coverage_complete`. `mca_changes` is mca's own record of the diff (`files_changed`, `untracked`, `patch_bytes`, `patch_truncated`) |
| `evidence` | The report checked against mca's activity ledger (`--include-activity`, used whenever `mca info` lists `activity`; null otherwise). `checks`: per claimed `passed`/`failed` check, the `observed` outcome of its last run (`passed`, `failed`, `timed_out`, `error`, `not_run`, `unknown`), `exit_code`, `runs`, `ran_as` (when matched loosely) and `verdict` (`consistent`, `contradicted`, `never_ran`, `unknown`). `citations`: per finding with `file` and `line`, `seen` (`read`, `written` for a file mca made or edited, `line_not_read`, `file_not_read`, `unknown`); on `--resume` and `--fork`, files read or written in the chat's earlier runs count too, and `unknown` also covers a chat with an earlier part the relay has no ledger for. `checks` and `counts` cover this run only. `counts`: commands run and failed, files read, searches, files written, web calls, contradicted, never_ran, unread_citations. `dropped`: ledger entries mca left out |
| `verification` | Your verdict. It stays `pending` until `relay.py verify` records `confirmed`, `partial` or `rejected` with the checks you ran |
| `notes`, `error` | Warnings (including a limit that ended the run), and the failure reason if there was one |
| `files` | Paths of the brief, raw output, `patch` and the rest |
| `worker`, `child` | Recorded PID, process-group and start identity used for cancellation and crash recovery |

`status: completed` means mca finished with a valid report. Whether the task is done is in `claimed.status` (mca's view) and `verification.verdict` (yours). An `orphaned` run keeps its session/worktree reservation until status can confirm that the recorded process group has stopped.

`mca.cost.run` is what this invocation cost and `mca.cost.session` the session's total so far, in `mca.cost.currency`; don't add up `session` values across resumes. `--max-cost` applies to each invocation.

## Verification

mca's report is evidence, not proof.

- Compare `claimed.changed_files` with `observed.changed_files`. Any difference needs an explanation. After `--resume` or `--reuse-worktree`, `observed` also covers the earlier work in that worktree, so don't credit all of it to the last worker.
- Read the whole diff: `git -C <worktree> diff <base>`, plus untracked files from `git -C <worktree> status`, or `files.patch`.
- Read `evidence` first. A `contradicted` or `never_ran` check is a false claim; say so in your report. `unknown` means the ledger dropped older entries.
- Rerun the acceptance checks yourself. A check mca marked `passed` doesn't count until you've run it, even when `evidence` calls it `consistent`.
- A finding whose citation is `line_not_read` or `file_not_read` may have come from grep output or may be made up: open the file before passing it on.
- Check every review finding against the code before you pass it on.
- Read `mca.permission_denials`. A denied command means a check didn't run.
- `observed.read_only_violation: true` or a non-empty `observed.commits` breaks the contract, so report it. (In a resumed or reused worktree, first check that the commits aren't from before this run.) The read-only check only sees changes git can see, and it also catches edits the user makes while mca runs.
