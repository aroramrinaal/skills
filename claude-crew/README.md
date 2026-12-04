# claude-crew

An open [Agent Skill](https://agentskills.io/specification) that lets Codex, Antigravity, mca, or any other Agent Skills agent hand a bounded task to a local Claude Code session, then check the result before reporting back.

The calling agent writes the brief, Claude reviews the code or implements the change in its own git worktree, and the calling agent verifies the result before anything reaches your branch.

## Use

Ask your agent:

- *"Use $claude-crew to have Claude review my uncommitted changes."*
- *"Ask Claude (opus, high effort) why `test_login` is flaky. Don't change anything."*
- *"Have Claude implement the retry fix in a worktree, then check its work."*

## Supported agents

| Agent | Global install folder | How it runs the relay |
|---|---|---|
| **Codex** (CLI, desktop app, IDE extension) | `~/.agents/skills/` | Escalated (unsandboxed) shell commands, a background run, then `status --wait` polls |
| **Antigravity** (desktop app and CLI) | `~/.gemini/config/skills/` | `run_command` with `BypassSandbox`; long waits are collected with `command_status` |
| **mca** (minimal-coding-agent) | `~/.agents/skills/` | `bash` tool; a background run, then polls of 45 s or less (its commands stop after 60 s) |
| Gemini CLI, OpenCode, Cursor, Pi, your own harness | that agent's skills folder, or a project's `.agents/skills/` | Any shell tool that can run a command outside its sandbox |
| Claude Code | not installed there | Not needed: Claude Code has its own subagents and worktrees |

The details each agent reads before its first run are in [`references/hosts.md`](skills/claude-crew/references/hosts.md). A custom harness can name itself in run records by setting `CLAUDE_CREW_HOST` and `CLAUDE_CREW_HOST_SESSION`.

## Requirements

- [Claude Code](https://code.claude.com/docs/en/getting-started) 2.1.259 or later, signed in. The relay checks the flags it needs and refuses older versions rather than running with weaker permissions.
- Python 3.9+, `git` and `ps`, on macOS or Linux.
- If `ANTHROPIC_API_KEY` is set in the agent's environment, Claude Code bills runs to that key instead of your subscription. `preflight` and every run record say so.
- An agent that can run shell commands with network access and access to Claude Code's stored credentials (outside its sandbox, where it has one).

## Install

```bash
npx skills add aroramrinaal/skills --skill claude-crew -g -a codex antigravity
```

Or, from a clone of this repository, symlink it into every supported agent's folder (it is never linked into `~/.claude/skills`):

```bash
./scripts/install.sh --skill claude-crew
```

Start a new chat in your agent afterwards so it picks up the skill. This package is not offered in the Claude Code plugin marketplace.

## How it works

The calling agent writes a bounded brief. [`scripts/relay.py`](skills/claude-crew/scripts/relay.py) runs Claude Code headless (`claude -p` with JSON output). Claude Code keeps its own context and tool loop; the calling agent checks its findings or changes before reporting back.

| | review | implement |
|---|---|---|
| Permission mode | `dontAsk` | `acceptEdits` |
| Tools | Read, Glob, Grep, Bash | Read, Glob, Grep, Edit, Write, Bash |
| Commands | Read-only git, plus `--allow` rules | Also file commands like `mkdir` and `mv` |
| Folder | The repo | A new worktree on branch `crew/<name>` |

Every run uses Claude's restricted profile, disables MCP, Chrome and skills, and sets a turn limit, a timeout and a structured report schema. Deny rules block state-changing git commands (`commit`, `push`, `reset`, `rebase`, `merge`, `checkout`, `switch`, `stash`, `worktree`, and the `git -C`/`git -c` forms that would slip past them), and deny beats any `--allow` rule. Each session is named `claude-crew <mode> <run_id>` so it is easy to find with `claude --resume`. User, project and local Claude settings and automatic `CLAUDE.md` loading are excluded, so the brief carries the repository's instructions. Managed policy still applies. These are tool permissions, not an OS sandbox: authorized shell commands can have side effects, and the read-only tripwire cannot see ignored files or changes outside the repository. Claude's commands run with `CLAUDE_CODE_SUBPROCESS_ENV_SCRUB`, so API keys, tokens and passwords in the environment are hidden from them (`--no-scrub-env` turns this off for a check that needs one), and host-control variables such as Antigravity's `ANTIGRAVITY_CSRF_TOKEN` never reach Claude at all. `--sandbox` adds Claude Code's own OS sandbox for Bash (Seatbelt on macOS, bubblewrap on Linux) with no unsandboxed retries, and fails the run rather than running unsandboxed where it is unavailable.

The skill tells agents to start runs in the background, because most agents stop a shell command after 10–60 seconds and a Claude run takes minutes. The background worker detaches into its own process group and session, so the agent can poll with `relay.py status <run_id> --wait <seconds>` within its own limits.

Active sessions and implementation worktrees belong to one relay run at a time. Resume inherits model, effort, command rules and limits; explicit options override them, and `--clear-allow` removes inherited command rules. Budget limits apply per invocation, not to the whole task. A session fork reuses the checkout and can run only after its current owner stops.

Cancellation stops the recorded process group, including children that outlive its leader. `status` reconciles crashed workers. If it cannot establish process ownership or confirm a stop, the run stays `orphaned`, keeps its reservation, and cannot be verified or resumed.

The relay calls the `claude` CLI directly rather than the [Agent SDK](https://code.claude.com/docs/en/agent-sdk/overview). That keeps the runtime to Python's standard library and uses your existing Claude sign-in with an explicit execution profile.

### Where things are kept

| Path | Contents |
|---|---|
| `~/.claude-crew/runs/<run_id>/` | The brief, Claude's raw output, and `run.json`: the request, Claude's claim, what git showed, the calling agent's verdict, and `host` (which agent and chat started it) |
| `~/.claude-crew/worktrees/` | Implementation worktrees |
| `~/.claude/projects/` | Claude Code's own transcript; open it with `claude --resume <session_id>` from the run's folder |

`CLAUDE_CREW_HOME` moves the state folder and `CLAUDE_CREW_BIN` points at a specific `claude` executable.

## Package layout

```text
claude-crew/
├── README.md
├── LICENSE
├── test/
│   ├── fixtures/fake_claude.py        # Stands in for the claude CLI; no model calls
│   ├── test_runner.py                 # Modes, resume, fork, errors, background runs
│   ├── test_regressions.py            # Permissions, tripwire, process ownership, crash recovery
│   ├── test_hosts.py                  # Host detection, worker rules, list --current
│   ├── test_cli_options.py            # Deny rules, --sandbox, fallback models, session names, result details
│   ├── test_skill_package.py          # Links, icons, running from a copied install
│   └── test_live_cli.py               # Opt-in smoke tests against the real claude CLI
└── skills/claude-crew/
    ├── SKILL.md
    ├── agents/openai.yaml             # Codex UI metadata and icons
    ├── assets/                        # Icons
    ├── references/hosts.md            # Per-agent sandbox, time limit and install notes
    ├── references/task-contract.md    # Brief template, Claude's report, the run record
    └── scripts/relay.py               # Runs Claude and writes the run record
```

## Tests

```bash
python3 -m unittest discover -s claude-crew/test -v
```

The suite uses a fake `claude` and disposable repositories, so it makes no model calls. To also run the live smoke tests with your own Claude credentials and usage:

```bash
CLAUDE_CREW_LIVE_TESTS=1 python3 -m unittest discover -s claude-crew/test -p test_live_cli.py -v
```

## Credits

- [GChavez0210/Claude-Delegate](https://github.com/GChavez0210/Claude-Delegate): scoping, the permission boundary, the structured report, verification
- [pejmanjohn/cc-plugin-codex](https://github.com/pejmanjohn/cc-plugin-codex): job lifecycle, background runs, thread tracking
- [amElnagdy/delegate-skills](https://github.com/amElnagdy/delegate-skills): brief writing, the relay pattern, the read-only git tripwire

## License

[MIT](LICENSE)
