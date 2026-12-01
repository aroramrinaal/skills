# OpenCode

## Where chats live

`~/.local/share/opencode/opencode.db` (SQLite in WAL mode; `$XDG_DATA_HOME/opencode` when set). Old versions used JSON files under `storage/`.

| Table | Key columns |
|---|---|
| `session` | `id` (`ses_…`), `title`, `directory`, `parent_id` (sub-agent tasks), `time_created`, `time_updated` (ms) |
| `message` | `id`, `session_id`, `data` (JSON: `role`, `time`, `modelID`, `providerID`, …) |
| `part` | `id`, `message_id`, `session_id`, `data` (JSON with `type`) |

Part types: `text` (`synthetic: true` means injected by OpenCode), `reasoning`, `tool` (`tool`, `callID`, `state.{status,input,output,error}`), `file`, `patch`, `compaction`, `subtask`, `agent`, `step-start`/`step-finish` (skipped).

The exporter snapshots the DB together with its `-wal`/`-shm` files before reading, because recent rows live in the WAL.
`raw/opencode-export.json` has the same shape as `opencode export <id>`: `{info, messages: [{info, parts}]}`.

## Current chat id

`OPENCODE_SESSION_ID` is set for shell commands in current OpenCode source (`packages/core/src/tool/plugin/shell.ts`).
Older releases (1.19.0 and before) don't set it. There the exporter falls back to the marker, then to the newest chat whose `directory` matches the cwd.
`OPENCODE=1` and `OPENCODE_PID` indicate that OpenCode is running.

## Built-in alternative

`opencode export [sessionID]` prints the chat as JSON, and `opencode session list --format json` lists chats. Useful for cross-checking.
