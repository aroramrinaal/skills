# Run options

Everything `relay.py run` takes beyond the basics in `SKILL.md`. `relay.py run --help` lists the same.

## Caller and name

Each new mca session is titled `mca-crew <host> · <mode> <name> · <last 4 characters of the run id>`, for example `mca-crew codex · implement opencode-go · 9c1c`. An unknown host or missing name is left out.

- `--host ID`: the agent you are running in (`claude-code`, `codex`, …). The relay uses it when the environment shows no agent or several, as when one agent starts another. If exactly one agent is detected, that one is recorded and a note says `--host` was ignored. `MCA_CREW_HOST` overrides both. Details: [hosts.md](hosts.md#how-the-host-is-chosen).
- `--name TEXT`: 2 to 4 words on the task. Past 48 characters it is shortened. Without it, an implement run takes its worktree's name (also with `--reuse-worktree`), a resume or fork keeps the earlier run's name, and other runs have none.
- A plain `--resume` continues the same session, so its title and labels stay as they were; `--name` then changes only the run record.
- **Labels.** If mca supports them (`tags` in `mca info`), a new session also gets `launcher=mca-crew`, `host`, `host_session` (your chat id), `role` (the mode), `run` (the run id) and `task` (the name). The user's own labels, from `MCA_TAGS` or else `headless.tags` in mca's config, are kept, except under those six keys or past mca's limit of 32.

## Model

- `--model WORD`: an alias, `provider/alias`, the provider's own model id, or a loose name. A loose name is resolved in this order: a provider id (`deepseek`) means that provider's default model; otherwise the first alias containing the word (`glm`, `kimi`, `flash`), on the default provider first. The record's `notes` say what it resolved to. A name that matches nothing is passed through as a raw id (OpenRouter takes any id).
- `--provider ID`: restricts `--model` to that provider.
- `relay.py models` prints each provider's key status, currency, default model and every alias with its effort levels; `--ready-only` keeps providers with a key, `--provider ID` one provider, and `--full` one row per model with ids, vision and context window.
- `--effort LEVEL`: only a level listed for that model in `relay.py models`. Otherwise the run is refused before it starts. If the user asked for a level the model lacks, take the nearest lower one (`medium` becomes `low` when the levels are `low`, `high`, `max`) and tell them.
- `--fallback-model MODEL`: switch once if the provider has an outage.
- `--openrouter-provider HOSTS`: pin OpenRouter's upstream hosts.
- Don't raise the model or effort because a command was denied or a check failed. Fix the brief or the `--allow` patterns instead.

## Permissions

- `--allow PATTERN` (repeatable) lets mca run matching bash commands, for example `"pytest *"` (`"Bash(pytest *)"` also works). `*` matches anything, and `pytest *` also covers bare `pytest`.
  - Every part of a chained or piped command must match.
  - Leading `VAR=value` assignments are not stripped, so write each check exactly as allowed.
  - Wildcard-only patterns are refused, and so are bare interpreters and shells (`python3 *`, `bash *`, `node *`, `npx *`), which would run any code. Name the check: `python3 -m pytest *`.
- Always allowed: read-only git, `ls` and `pwd`.
- Always denied, whatever you allow: state-changing git commands (`commit`, `push`, `reset`, `checkout`, `-C`, …) and GitHub writes. `--deny PATTERN` adds more.
- `--sandbox` runs mca's bash in the OS sandbox (Seatbelt on macOS, bubblewrap on Linux): no network, writes only in the working folder and `--add-dir` folders, and credential folders under `$HOME` can't be read. Use it whenever the checks don't need the network. The run is refused if no sandbox is available.
- `--no-scrub-env`: by default, bash runs without API keys, tokens or passwords in its environment. Use this only when a check needs one, and say why in your report.
- `--web` offers web search and fetch. Without it, an mca that supports `--no-web` gets it, so web tools are never built whatever the user's `/web` setting or config says.
- `--deny-read PATH` (repeatable) hides a file or folder from the worker: `read`, `grep`, `write` and `edit` refuse it and searches leave it out. Use it to keep a verifier's tests or another worker's files out of view. Git history is not hidden, so keep hidden material uncommitted.
- `--write-scope PATH` (repeatable) gives the only paths `write` and `edit` may change, so workers sharing one tree stay apart. A refused write tells the worker to say in its report what else needs changing.
- Both need `--sandbox`, since only the OS sandbox holds bash to them; without it the run is refused. Give workspace-relative paths: mca resolves them in the folder it runs in (an implement run's worktree). Both are inherited on resume and fork, and new paths add to the inherited ones.
- `--add-dir DIR` gives mca another folder.
- `--attach PATH` (a file, folder, glob, or `path#10-40`) adds files to the brief.
- `--image PATH` adds a screenshot, for models with vision.

## Limits (per invocation)

| Flag | Default | Notes |
|---|---|---|
| `--max-turns` | 40 | |
| `--max-tool-calls` | 80 | |
| `--max-cost` | none | In the provider's currency. Set it for a pricier pay-as-you-go model. |
| `--timeout` | 1800 s | Seconds before the relay stops mca. |
| `--max-duration` | timeout minus a margin | Leaves time for a slow run to end with a report. |
| `--compact-at` | 120k tokens or 75% of the model's window, whichever is lower | mca shrinks the conversation at this size, because every request resends it. Takes a token count (`200k`), a percentage or `off`. Raise it only when the task needs more in context at once: compaction loses detail. |
| `--bash-timeout` | 60 s | How long one bash command may run. |
| `--bash-timeout-max` | 300 s | Raise it for slow test suites. |

A limit that ends the run still produces a report. `flags` says which limit ended it.

## Implement runs

- `--worktree NAME` creates `~/.mca-crew/worktrees/…` on branch `crew/NAME`.
- `--base REF` starts it from another commit (default `HEAD`). The user's uncommitted changes are not in it.
- `--reuse-worktree RUN` starts a fresh session in an earlier run's worktree instead (below).
- For a long run, ask mca in the brief to keep `NOTES.md` (goal, what it tried, next steps) and to reread it after a compaction.

## Follow-ups

| Next step | Use |
|---|---|
| Same model | `--resume RUN` |
| Different model, implement | `--reuse-worktree RUN --model WORD` |
| Different model, scout or review | a new run with the same `--cwd` |
| Same model, different effort | `--resume RUN --fork --effort LEVEL` |
| Different model that really needs the old conversation | `--resume RUN --fork --model WORD` |

A session or worktree belongs to one active run at a time.

### Fresh session in an existing worktree

`relay.py run --reuse-worktree RUN --host ID --name "polish retries" --model kimi --allow "npm test *" --max-cost 2 --wait SECONDS --brief -`

- `RUN` is a finished implement run whose worktree still exists. Its uncommitted changes stay as they are, and the worker is told to start with `git status` and `git diff HEAD --stat`, then diff the files that matter one by one (mca cuts long command output), and to build on them.
- The worktree's path, branch and base commit carry over. Nothing else does: no conversation, model, effort, limits, `--config`, `--allow`/`--deny`, `--add-dir`, `--sandbox` or `--web`. Pass what the new run needs and write a self-contained brief.
- It can't be combined with `--resume`, `--fork`, `--worktree` or `--base`. Leave out `--mode` and `--cwd`.
- `changed_files`, commits and the diff against the base include the earlier work. To see only the new worker's part, compare with the earlier run's `files.patch`.

### Resume and fork

- `--resume RUN` continues the same mca session, folder and mode.
- mca keeps a session's provider, model and effort. `--fork` continues a copy under a new session id, where they can change. With `--effort` alone the fork stays on the session's own model (after a `--fallback-model` switch, the one it began with). For a session the relay has no record of, name the model too.
- A different provider or model has none of the conversation cached, so it reads all of it at full input price before doing any work. The relay refuses such a fork when the session's last known context is over 50,000 tokens. `--allow-large-fork` overrides that. If the size is unknown, the fork runs and `flags` says so. Forks that keep the provider and model are not checked.
- With `--allow-large-fork`, `--compact-at` matters. An mca that checks the limit before the first request shrinks an over-limit chat before starting: it clears old tool output, or summarizes the chat from a trimmed copy. Older builds send the whole chat first. The relay can't tell which one you have.
- On a resume or fork, limits, `--allow`/`--deny`, `--add-dir`, `--sandbox` and `--web` are inherited. Explicit options override them, new patterns add to the inherited ones, and `--clear-allow`, `--clear-deny` and `--clear-add-dir` drop them first.
- `--compact-at` is inherited too. The exception is a fork onto another model: a default limit is worked out again for the new model's window, and only one you set yourself carries over. Records from before this rule don't say which it was, so there `75`, the old default, counts as a default unless that same run passed it.

## Output and other commands

- `run`, `status`, `verify` and `cancel` print the short view. `--full` (or `MCA_CREW_OUTPUT=full`) prints the whole record, which is also saved as `run.json` in the `record` folder.
- `--background` returns at once. `--wait SECONDS` returns when the run finishes or the wait ends.
- `status RUN… --wait SECONDS` waits for every run listed.
- `messages RUN_OR_SESSION [WHICH]` prints any message of a worker's chat by number ([below](#messages-read-a-workers-chat)).
- `list` shows recent runs, and `list --current` only this chat's. Give it the same `--host` as `run`.
- `cancel RUN` stops a run: mca gets SIGTERM first, so it saves its session.
- The user can watch any worker session live with `mca -r <session_id>`, or in mca's `/sessions` under **Agent workers**. It opens read-only and never takes the worker's lock, so the run, `--resume` and `messages` work as before while it is watched. Its title names the calling agent and the task ([Caller and name](#caller-and-name)).
- When the relay runs inside an mca session (`MCA_SESSION_ID` is set), the worker gets that session as `MCA_PARENT_SESSION_ID`, so mca's saved sessions show which session started which worker. `TRACEPARENT` and `TRACESTATE`, if set, pass through to mca unchanged.
- `MCA_CREW_HOME` moves the state folder, `MCA_CREW_BIN` points at a specific mca, `MCA_CREW_CONFIG` names an mca deployment config, and `MCA_CREW_DATA_DIR` keeps worker sessions in their own folder.

### `messages`: read a worker's chat

`relay.py messages RUN_OR_SESSION [WHICH]` prints an mca session's prompts and final responses, without tool calls or thinking. It is read-only and makes no model call. It needs an mca that lists `session-messages` in `mca info`. Without that, `status RUN --full` still has a run's own report.

**Reference.** A run id means that run's whole mca session. A `ses_…` id can be any mca session, with or without a relay run, such as one the user started. With `MCA_CREW_DATA_DIR` set, only sessions in that folder are found.

**Numbers.** Turn 1 is messages 1 (the prompt) and 2 (the final response), turn 2 is 3 and 4, and so on, also for failed or running turns. They count through the whole session, so a resumed session holds the messages of every run in it, and `last` is the session's newest response, not necessarily that of the run you named.

| `WHICH` | Prints |
|---|---|
| left out | An outline of every message, with `chars` and a `preview` instead of the content |
| `5` | Message 5, here the third prompt |
| `last` | The newest final response |
| `last-1` | The newest prompt |
| `2..4`, `3..last` | A range |
| `1,5` | Several |
| `all` | The whole chat; check `chars` in the outline first |

**Output.** `run_id` (only if you gave a run id), `session_id`, `total` and `messages`. Empty fields are left out of each message; content is never shortened.

| Message field | Meaning |
|---|---|
| `number`, `turn`, `role`, `at` | Its number, its turn, `user` or `assistant`, and the time |
| `text` | The prompt, or the final response when it is plain text |
| `steers` | Prompts only: what the user added while the turn was running |
| `structured_output` | Responses only: the report as an object, in place of `text` |
| `status` | Responses only: `done`, `error`, `canceled`, `running` or `incomplete` |
| `stop_reason`, `error`, `provider`, `model` | Responses only: how it ended and what served it |

There are no `flags`, evidence checks or cost here. Use `status RUN` for those.

The exit code is mca's: 1 if a response you picked isn't `done`, with the JSON still printed. An unknown session, a bad `WHICH` or a number out of range prints mca's message in `error`.
