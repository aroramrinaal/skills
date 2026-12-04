# session-takeout

An open [Agent Skill](https://agentskills.io/specification) that exports a coding-agent chat into a folder you can read, keep, and share. Like Google Takeout, for your agent sessions.

Ask your agent to *"export this chat"* (or *"export my chat called …"*) and you get:

```text
~/Desktop/Agent Sessions/
└── Claude Code - Agent skill for chat export (2026-12-01)/
    ├── SUMMARY.md                     # Written by the agent: goal, steps, decisions, files, open items
    ├── conversation-only.md           # Just your messages and the agent's replies
    ├── transcript-with-tool-logs.md   # Everything: thinking, tool calls, tool results
    ├── metadata.json                  # Agent, id, folder, dates, counts, links, changed files, cost, redaction counts
    └── raw/                           # Verbatim copy of the agent's own session files
```

## Supported agents

| Agent | Where chats live | How the current chat is found |
|---|---|---|
| **Claude Code** (CLI + desktop) | `~/.claude/projects/<cwd>/<id>.jsonl` | `CLAUDE_CODE_SESSION_ID` |
| **Codex** (CLI + desktop) | `~/.codex/sessions/YYYY/MM/DD/rollout-*-<id>.jsonl` (archived: `.jsonl.zst`) | `CODEX_THREAD_ID` |
| **OpenCode** | `~/.local/share/opencode/opencode.db` (SQLite) | `OPENCODE_SESSION_ID` (recent versions); otherwise marker or newest chat in the folder |
| **Antigravity** | `~/.gemini/antigravity/conversations/<id>.db` (SQLite + protobuf) | `ANTIGRAVITY_CONVERSATION_ID` |
| **Pi** | `~/.pi/agent/sessions/--<cwd>--/<ts>_<id>.jsonl` (tree) | `PI_SESSION_FILE` |
| **mca** (minimal-coding-agent) | `~/.local/share/mca/sessions/<project>/<id>.jsonl` | `MCA_SESSION_ID` (builds before it: marker or newest chat in the folder) |

Every env var above was checked against the agent's own code or by running the agent. Per-agent format notes are in [`references/`](skills/session-takeout/references/).

## How it works

1. **Detect the agent** by walking up the process tree (the innermost `claude`, `codex`, `opencode`, Antigravity `language_server`, `pi`, or `mca`), then fall back to env vars.
2. **Find the chat**, in this order: the agent's own session-id env var → a random marker the agent wrote into its own log → the newest chat for the current folder. The method used is recorded in `metadata.json` as `detection`.
3. **Render** with [`scripts/takeout.py`](skills/session-takeout/scripts/takeout.py), a standard-library-only Python CLI (3.10+) whose code lives in the `takeout_lib` package beside it, one module per agent. It reads agent storage read-only and snapshots live SQLite databases (db + WAL + SHM) to a temp copy before opening them.
4. **Redact** API keys, tokens, JWTs, private keys, URL credentials, and `*_TOKEN=`/`*_SECRET=`-style assignments in the Markdown and metadata. This is on by default; `raw/` stays verbatim.
5. **Summarise.** The agent writes `SUMMARY.md` itself: for the current chat the whole conversation is already in its context, so no extra API call is needed. The export prints `for_summary` (a ready header line with local dates, the links the chat used, changed files, commits, and cost where the agent records it), so the agent reads nothing back from the export folder. It pipes the summary to `takeout.py summary`, which writes it with the same redaction, even where the agent's file tools can't write outside its workspace.

## Use the script directly

```bash
S=~/.agents/skills/session-takeout/scripts/takeout.py
python3 $S detect                                   # which agent and chat is this?
python3 $S list --limit 10                          # recent chats across all agents
python3 $S export                                   # export the current chat
python3 $S export --agent codex --session <id>      # a specific chat
python3 $S export --title "pricing page" --dest ~/Documents/exports
python3 $S summary --folder "<export folder>" < summary.md   # write SUMMARY.md (redacted)
```

Flags: `--no-redact`, `--no-raw`, `--max-tool-chars N` (default 8000, `0` = unlimited), `--marker <token>` (fallback detection).

## Installation

```bash
npx skills add aroramrinaal/skills --skill session-takeout -g
```

Or, from Claude Code:

```text
/plugin marketplace add aroramrinaal/skills
/plugin install session-takeout@aroramrinaal-skills
```

## Package layout

```text
session-takeout/
├── .claude-plugin/plugin.json
├── README.md
├── LICENSE
├── test/test_takeout.py               # Synthetic chats for all six agents in a temp HOME
└── skills/session-takeout/
    ├── SKILL.md
    ├── agents/openai.yaml             # Codex UI metadata
    ├── references/                    # One storage/format note per agent
    └── scripts/
        ├── takeout.py                 # The entry point agents run
        └── takeout_lib/               # The exporter, one level deep
            ├── agent_<name>.py        # One adapter per agent (six of them)
            ├── agents.py              # Adapter registry; how to add an agent
            ├── detection.py           # Which agent and chat is current
            ├── redaction.py           # Secret redaction
            ├── rendering.py           # Markdown output
            ├── export.py              # Export folder and metadata.json
            ├── cli.py                 # Subcommands
            └── …                      # constants, errors, model, util, protobuf, facts
```

Adding an agent means one new `takeout_lib/agent_<name>.py`, a line in `agents.py`, its rows in `constants.py`, and a `references/<name>.md`; the steps are in [`agents.py`](skills/session-takeout/scripts/takeout_lib/agents.py). Keep the package one level deep: the repo's validator and installer compile-check only `scripts/*.py` and `scripts/<dir>/*.py`.

## Tests

```bash
python3 -m unittest discover -s session-takeout/test -v
```

## License

[MIT](LICENSE)
