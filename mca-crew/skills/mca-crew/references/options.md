# Run options

Everything `relay.py run` takes beyond the basics in `SKILL.md`. `relay.py run --help` lists the same.

## Model

- `--model WORD`: an alias, `provider/alias`, the provider's own model id, or a loose name. A loose name is resolved in this order: a provider id (`deepseek`) means that provider's default model; otherwise the first alias containing the word (`glm`, `kimi`, `flash`), on the default provider first. The record's `notes` say what it resolved to. A name that matches nothing is passed through as a raw id (OpenRouter takes any id).
- `--provider ID`: restricts `--model` to that provider.
- `--effort LEVEL`: only a level listed for that model in `relay.py models`. Otherwise the run is refused before it starts.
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
- `--web` offers web search and fetch.
- `--add-dir DIR` gives mca another folder.
- `--attach PATH` (a file, folder, glob, or `path#10-40`) adds files to the brief.
- `--image PATH` adds a screenshot, for models with vision.

## Limits (per invocation)

| Flag | Default | Notes |
|---|---|---|
| `--max-turns` | 40 | |
| `--max-tool-calls` | 80 | |
| `--max-cost` | none | In the provider's currency. |
| `--timeout` | 1800 s | Seconds before the relay stops mca. |
| `--max-duration` | timeout minus a margin | Leaves time for a slow run to end with a report. |
| `--compact-at` | 75% of the context window | Keeps long runs inside it. |
| `--bash-timeout` | 60 s | How long one bash command may run. |
| `--bash-timeout-max` | 300 s | Raise it for slow test suites. |

A limit that ends the run still produces a report. `flags` says which limit ended it.

## Implement runs

- `--worktree NAME` creates `~/.mca-crew/worktrees/…` on branch `crew/NAME`.
- `--base REF` starts it from another commit (default `HEAD`). The user's uncommitted changes are not in it.
- For a long run, ask mca in the brief to keep `NOTES.md` (goal, what it tried, next steps) and to reread it after a compaction.

## Resume and fork

- `--resume RUN` continues the same mca session, folder and mode.
- mca keeps a session's provider, model and effort. To change any of them, add `--fork`, which continues a copy under a new session id.
- Limits, `--allow`/`--deny`, `--add-dir`, `--sandbox` and `--web` are inherited. Explicit options override them, new patterns add to the inherited ones, and `--clear-allow`, `--clear-deny` and `--clear-add-dir` drop them first.
- A session or worktree belongs to one active run at a time.

## Output and other commands

- `run`, `status`, `verify` and `cancel` print the short view. `--full` (or `MCA_CREW_OUTPUT=full`) prints the whole record, which is also saved as `run.json` in the `record` folder.
- `--background` returns at once. `--wait SECONDS` returns when the run finishes or the wait ends.
- `status RUN… --wait SECONDS` waits for every run listed.
- `list` shows recent runs, and `list --current` only this chat's.
- `cancel RUN` stops a run: mca gets SIGTERM first, so it saves its session.
- The user can open any worker session with `mca -r <session_id>`. It is titled `mca-crew <mode> <run_id>`.
- `MCA_CREW_HOME` moves the state folder, `MCA_CREW_BIN` points at a specific mca, `MCA_CREW_CONFIG` names an mca deployment config, and `MCA_CREW_DATA_DIR` keeps worker sessions in their own folder.
