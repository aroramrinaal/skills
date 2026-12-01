# mca (minimal-coding-agent)

## Where chats live

`$XDG_DATA_HOME/mca/` (default `~/.local/share/mca/`; `MCA_DATA_DIR` overrides it):

- `sessions/<project-key>/<session-id>.jsonl`: one append-only file per chat. The id looks like `ses_` followed by a countdown timestamp and random characters, so the newest chats sort first.
- `index.jsonl`: one line per change, `{id, cwd, title, created, updated, …}`. The last line per id wins.
- `blobs/<sha256>`: system prompts, tool lists, images, and tool output over 32 KB, referenced as `{"blob": "<sha>"}`.

## Current chat id

mca's bash tool does not expose the session id (it passes `process.env` minus provider keys). So the current chat is found with the marker fallback, or as the newest chat in the folder. mca writes each `request` line, including its tool calls, before running those tools, so a single `export --marker …` call can already find its own marker.
mca runs as `node …/mca`, which the exporter matches in the process tree.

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
