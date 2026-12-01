# mca (minimal-coding-agent)

## Where chats live

`$XDG_DATA_HOME/mca/` (default `~/.local/share/mca/`; `MCA_DATA_DIR` overrides it):

- `sessions/<project-key>/<session-id>.jsonl`: one append-only file per chat. The id looks like `ses_` followed by a countdown timestamp and random characters, so the newest chats sort first.
- `index.jsonl`: one line per change, `{id, cwd, title, created, updated, …}`. The last line per id wins.
- `blobs/<sha256>`: system prompts, tool lists, images, and tool output over 32 KB, referenced as `{"blob": "<sha>"}`.

## Current chat id

mca's bash tool (`src/tools/bash.ts`) strips any inherited session variables and sets `MCA_SESSION_ID` (`ses_…`) and `MCA_SESSION_FILE` (absolute path to the `.jsonl`) while recording a session. The exporter reads `MCA_SESSION_ID` first and falls back to `MCA_SESSION_FILE`.
Older builds (and `--no-session` runs) don't set them; for older builds the exporter falls back to the marker or the newest chat in the folder. mca runs as `node …/mca` (or `minimal-coding-agent/dist/cli.js`), which the exporter matches in the process tree.

## Format

Every line is `{"v": 1, "seq", "t", "type", …}`.

| `type` | Rendered as |
|---|---|
| `session` | cwd, start time, git branch, mca version |
| `prompt` | user turn (`text` as typed; the duplicated `message` role `user` is skipped) |
| `request` | `message.reasoning` → thinking, `message.content` → reply, `message.tool_calls[].function` → tool calls; `partial` → interrupted note |
| `message` role `tool` | tool result (`content` may be a blob ref) |
| `tool` with `ok: false` | marks that result as an error |
| `title` | title (the last one wins) |
| `task_end` with `canceled`/`error` | system note |

## Built-in alternative

`mca sessions show <id>` prints a saved chat. mca already replaces provider keys with `[redacted]` in its own files.
