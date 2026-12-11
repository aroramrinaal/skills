# mca-crew

An open [Agent Skill](https://agentskills.io/specification) that lets Claude Code, Codex, Antigravity, Gemini CLI, OpenCode, Cursor, Pi, mca itself, or any other Agent Skills agent hand a bounded task to a local [Minimal Coding Agent](https://github.com/aroramrinaal) (`mca`) session running headless, on whichever provider and model your mca config offers. Then the calling agent checks the result before reporting back.

The calling agent writes the brief and picks a model, often a much cheaper one than its own. mca reviews the code, or implements the change in its own git worktree. The calling agent verifies the result before anything reaches your branch.

## Use

Ask your agent:

You write plain words; the calling agent turns them into a relay call. Put a model name after the skill name if you want one:

- *"/mca-crew deepseek where would we touch to add rate limiting? Use a subagent to explore so you don't read everything."*
- *"$mca-crew glm research how other CLIs store OAuth tokens, then tell me what fits us."*
- *"Use $mca-crew to have mca review my uncommitted changes with a flash model."*
- *"Ask mca on DeepSeek why `test_login` is flaky. Don't change anything."*
- *"Have mca implement the retry fix in a worktree, sandboxed, then check its work."*
- *"Get a second opinion on this diff from two different model families in parallel."*

## Supported agents

| Agent | Global install folder | How it runs the relay |
|---|---|---|
| **Claude Code** (CLI, desktop app, IDE extensions) | the `mca-crew` plugin, or `~/.claude/skills/` | Bash tool outside its sandbox; a background run, then `status --wait` polls |
| **Codex** (CLI, desktop app, IDE extension) | `~/.agents/skills/` | Escalated (unsandboxed) shell commands, a background run, then `status --wait` polls |
| **Antigravity** (desktop app and CLI) | `~/.gemini/config/skills/` | `run_command` with `BypassSandbox`; long waits are collected with `command_status` |
| **mca** (only when you ask it to delegate) | `~/.agents/skills/` | `bash` tool in Build mode; polls of 45 s or less. One hop only: workers can't start workers |
| Gemini CLI, OpenCode, Cursor, Pi, your own harness | that agent's skills folder, or a project's `.agents/skills/` | Any shell tool that can run a command outside its sandbox |

Per-agent details are in [`references/hosts.md`](skills/mca-crew/references/hosts.md).

## Requirements

- `mca` with headless schema 1: `mca info --json` must list the `bare`, `bash-allow`, `bash-deny`, `include-patch`, `json`, `json-schema`, `keep-incomplete`, `plan-bash`, `scrub-env`, `session-id` and `title` features. `preflight` checks this and refuses older builds rather than running with weaker permissions.
- At least one provider's API key in the calling agent's environment (`preflight` and `models` show which are set). mca ships OpenRouter, DeepSeek, Fireworks, Sarvam, StepFun, MiniMax, OpenCode Console and OpenCode Go; SKILL.md lists their models so the calling agent picks one without a lookup.
- Python 3.10+, `git` and `ps`, on macOS or Linux. `--sandbox` needs `sandbox-exec` (macOS) or `bwrap` (Linux).

## Install

```bash
npx skills add aroramrinaal/skills --skill mca-crew -g
```

In Claude Code:

```text
/plugin marketplace add aroramrinaal/skills
/plugin install mca-crew@aroramrinaal-skills
```

Or, from a clone of this repository, symlink it into every supported agent's folder:

```bash
./scripts/install.sh --skill mca-crew
```

Start a new chat in your agent afterwards so it picks up the skill.

## How it works

[`scripts/relay.py`](skills/mca-crew/scripts/relay.py) runs `mca run --output-format json --bare` with the brief on stdin and a JSON schema for the final report. It first checks the request against `mca info --json`: the provider exists and has a key, the effort is one the model offers, the sandbox is available. Bad requests fail before any model call.

| | scout (default) | review | implement |
|---|---|---|---|
| For | exploring, locating, researching (`--web`) | bugs, audits, second opinions | a focused change |
| mca mode | Plan (read-only) | Plan (read-only) | Build |
| Tools | read, grep, git_status, bash | the same | also write, edit |
| Bash | read-only git, `ls`, `pwd`, plus your `--allow` patterns; write redirections blocked | the same | the same, plus your `--allow` patterns |
| Folder | the repo | the repo | a new worktree on branch `crew/<name>`, or an earlier run's (`--reuse-worktree`) |

The calling agent is usually the expensive model, so the relay keeps its side cheap:

- **Loose model names.** `--model deepseek`, `glm` or `kimi` resolve to a configured model.
- **One call.** `run --wait` starts the run and waits for it.
- **A short JSON view.** It holds the report, cost and anything to worry about, about a tenth the size of the full record.
- **Several runs at once.** `status A B --wait` waits for all of them.
- **Any message by number.** `messages` outlines a worker's chat, then prints just the prompts or final responses you pick (needs an mca that lists `session-messages`).

Every run:

- **Never gets:** `publish`, `git_sync`, `github`, `github_write` or `skill`, and loads no project instructions, skills or saved preferences (`--bare`).
- **Always denied:** state-changing git commands (`commit`, `push`, `reset`, `rebase`, `merge`, `checkout`, `switch`, `restore`, `stash`, `worktree`, `config`, the `git -C`/`git -c` forms and `--output`), plus GitHub writes. mca checks deny patterns against every chained segment, including ones with `VAR=1`, `env` or `nohup` in front. Deny always beats allow.
- **Environment:** bash runs with secrets scrubbed (`--scrub-env`; `--no-scrub-env` turns it off). Host control variables and an outer mca's session never reach mca. The session id is chosen up front, so a run that times out can still be resumed.
- **Stops cleanly:** with `--keep-incomplete`, stopped work stays in the session. A `--max-duration` is derived from the timeout, so a slow run still ends with a report.
- **`--sandbox`:** adds the OS sandbox for bash: no network, writes only in the workspace, credential folders hidden.

When mca has an activity ledger (`mca info` lists `activity`), every run passes `--include-activity`. mca then reports the bash commands that ran, with exit codes, and the lines each file was read at. The relay checks the report against that in `evidence`: a check claimed as passed that failed or never ran, are flagged as `evidence:`, and a finding citing a line mca never read (often one it saw in a grep preview) as `unread:`, in the record and its `notes`. For citations, what the worker read in earlier runs of the same chat counts too; a claimed check must have run in this one. The run's status and mca's claim stay as reported.

mca keeps a session's provider, model and effort on resume. The relay enforces that up front. To hand work to a different model, `--reuse-worktree RUN` starts a fresh session in an earlier run's worktree, on top of its uncommitted changes and without the old conversation. `--fork` copies the conversation too, which the new model has to read uncached, so the relay refuses to fork a large one onto another model unless you add `--allow-large-fork`.

So you can tell sessions apart in mca's `/sessions`, each one's title names the agent that started it (`--host`, or detected from its environment) and the task (`--name`, or the worktree's name). If mca supports labels (`mca info` lists `tags`), the same details are saved as labels next to your own from `MCA_TAGS` or `headless.tags`.

Cancellation sends SIGTERM first, so mca saves and unlocks the session, then stops the whole process group. `status` reconciles crashed workers; if a stop can't be confirmed, the run stays `orphaned` and keeps its reservation.

### Where things are kept

| Path | Contents |
|---|---|
| `~/.mca-crew/runs/<run_id>/` | The brief, the worker's instructions, the report schema, the exact `mca run` argv, mca's raw output, `mca.patch`, and `run.json`: the request, mca's claim, what git showed, cost, and the calling agent's verdict |
| `~/.mca-crew/worktrees/` | Implementation worktrees |
| mca's data folder | The worker sessions themselves, titled with the calling agent and the task, such as `mca-crew codex · implement opencode-go · 9c1c`; watch one live, read-only, with `mca -r <session_id>`. `MCA_CREW_DATA_DIR` keeps them in a separate folder |

`MCA_CREW_HOME` moves the state folder, `MCA_CREW_BIN` points at a specific `mca`, and `MCA_CREW_CONFIG` names an mca deployment config for every run.

## Package layout

```text
mca-crew/
├── .claude-plugin/plugin.json
├── README.md
├── LICENSE
├── test/
│   ├── fixtures/fake_mca.py          # Stands in for mca; no model calls
│   ├── test_runner.py                # Modes, resume, fork, results, background runs
│   ├── test_followups.py             # Worktree reuse, the large-fork guard, effort-only forks, compaction limits
│   ├── test_regressions.py           # Permissions, tripwire, process ownership, crash recovery
│   ├── test_hosts.py                 # Host detection, environment hygiene, nesting limit
│   ├── test_labels.py                # Session titles, run names, labels
│   ├── test_cli_options.py           # Checks against mca info, flag translation
│   ├── test_evidence.py              # Claimed checks and citations vs mca's activity ledger
│   ├── test_fast_path.py             # Loose model names, scout default, run --wait, the short view
│   ├── test_messages.py              # `messages`: a session's prompts and responses by number
│   ├── test_skill_package.py         # Links, icons, modular layout, running from a copied install
│   └── test_live_cli.py              # Opt-in smoke tests against the real mca
└── skills/mca-crew/
    ├── SKILL.md
    ├── agents/openai.yaml
    ├── assets/
    ├── references/hosts.md           # Per-agent sandbox, time limit and install notes
    ├── references/task-contract.md   # Brief template, the report, the run record
    ├── references/options.md         # Every run option
    ├── references/models.md          # mca's built-in models and their effort levels
    └── scripts/
        ├── relay.py                  # Entry point
        └── mca_crew_lib/             # One module per concern; see __init__.py for the map
            ├── policy.py             # The permission boundary (tools, allow/deny, env)
            ├── command.py            # Run record -> `mca run` argv
            ├── labels.py             # The run's name, session title and labels
            ├── hosts.py              # Which agent is calling
            ├── discovery.py          # `mca info --json`
            ├── followup.py           # Worktree reuse, a fork's model, the large-fork guard
            ├── request.py            # Inheritance and validation
            ├── results.py            # mca's result -> record; git observation
            ├── evidence.py           # The report vs mca's activity ledger
            ├── digest.py             # The short view commands print
            ├── messages.py           # `messages`: a session's chat by number
            └── ...
```

When mca gains a `run` flag, wire it through four modules:

1. Add the relay option in `cli.py`.
2. Add its default in `constants.DEFAULT_REQUEST`.
3. Validate it in `request.py`.
4. Translate it in `command.mca_args`.

## Tests

```bash
python3 -m unittest discover -s mca-crew/test -v
```

The suite uses a fake `mca` and disposable repositories, so it makes no model calls. To also run the live smoke tests with your own provider keys (pick a cheap model):

```bash
MCA_CREW_LIVE_TESTS=1 MCA_CREW_LIVE_MODEL=<cheap-alias-or-id> python3 -m unittest discover -s mca-crew/test -p test_live_cli.py -v
```

## License

[MIT](LICENSE)
