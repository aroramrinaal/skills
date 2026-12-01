# Pi

Pi coding agent (`earendil-works/pi`, formerly `badlogic/pi-mono`).

## Where chats live

`~/.pi/agent/sessions/--<cwd>--/<timestamp>_<session-id>.jsonl`

- The `<cwd>` part is the absolute path with the leading `/` removed and `/`, `\`, `:` replaced by `-` (`src/core/session-manager.ts`).
- `PI_CODING_AGENT_DIR` moves `~/.pi/agent`; `PI_CODING_AGENT_SESSION_DIR` (or `--session-dir`) moves `sessions/`.

## Current chat id

Pi's bash tool sets `PI_SESSION_ID` and `PI_SESSION_FILE` (an absolute path to the `.jsonl`) for every command (`src/core/tools/bash.ts`). The exporter prefers `PI_SESSION_FILE`.

## Format

JSONL. The first line is the header `{"type":"session","version":3,"id","timestamp","cwd"}`. Every other entry has `id`, `parentId`, and `timestamp`, which together form a **tree** (`/tree`, `/fork`).
The exporter renders the active branch: it starts at the last entry in the file and follows `parentId` back to the root. Entries on abandoned branches are counted in `metadata.json` (`entries_on_other_branches`) but not rendered.

| Entry `type` | Rendered as |
|---|---|
| `message` with role `user` | user turn (`content`: string, or `text`/`image` blocks) |
| `message` with role `assistant` | `text`, `thinking` (skipped if `redacted`), `toolCall` (`name`, `arguments`) |
| `message` with role `toolResult` | tool result (`toolName`, `isError`, `content` blocks) |
| `compaction`, `branch_summary` | context compacted (with its `summary`) |
| `custom_message` with `display: true` | system note |
| `model_change` | model list in metadata |
| `session_info` | title (`name`) |

## Built-in alternative

`/export` writes HTML or JSONL; `/share` uploads to a gist or Radius. Neither produces a summary or a redacted copy.
