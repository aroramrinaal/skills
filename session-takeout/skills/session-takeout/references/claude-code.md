# Claude Code

Covers the terminal CLI and the desktop app (both write the same files).

## Where chats live

`~/.claude/projects/<cwd-with-slashes-as-dashes>/<session-id>.jsonl` (`CLAUDE_CONFIG_DIR` overrides `~/.claude`).
The folder name is lossy (`/` and `.` both become `-`), so the real cwd is read from the records' `cwd` field.

Next to the file, `<session-id>/` may hold:

- `custom-title.json`: `{"customTitle": "..."}`
- `subagents/agent-<id>.jsonl` (+ `.meta.json`): sub-agent transcripts
- `tool-results/`: large tool outputs spilled to disk

The exporter copies the `.jsonl` and that whole folder into `raw/`.

## Current chat id

`CLAUDE_CODE_SESSION_ID` is set in every shell the agent runs (verified on 2.1.x). `CLAUDECODE=1` is set too.

## Format

One JSON object per line. Rendered record types:

| `type` | What it holds |
|---|---|
| `user` | `message.content` is a string or a list of `text` / `image` / `tool_result` blocks |
| `assistant` | `message.content` blocks: `text`, `thinking`, `tool_use`; one block per record, records share `message.id` |
| `custom-title` | `customTitle`, the latest one wins |
| `summary` | Older versions' auto title |

Skipped on purpose: `isMeta` user records (skill bodies, slash-command expansions), `isSidechain` records, and every bookkeeping type (`attachment`, `api-request*`, `file-history-snapshot`, `queue-operation`, …).
`isCompactSummary` user records become a "context compacted" marker. `<system-reminder>…</system-reminder>` blocks are stripped from user text.

## Built-in alternative

`/export` copies a plain-text conversation to the clipboard or a file. It has no tool results, no metadata, and no summary.
