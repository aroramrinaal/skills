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
| `session` | cwd, start time, git branch and remote, mca version, starting mode |
| `prompt` | user turn (`text` as typed; the duplicated `message` role `user` is skipped); a changed `mode` adds a "Switched to … mode" note |
| `request` | `notice` → note (e.g. the tool budget ran out), `message.reasoning` → thinking, `message.content` → reply, `message.tool_calls[].function` → tool calls; `partial` → interrupted note; `usage` and `cost` → `usage` |
| `message` role `tool` | tool result (`content` may be a blob ref) |
| `tool` with `ok: false` | marks that result as an error |
| `instructions` | trigger `user` on a `SKILL.md` → "Skill loaded by the user" note; other files → transcript line (a model's own `skill` call already shows as a tool call) |
| `permission` | transcript line with the tool, resource, and the person's answer |
| `compaction` | `summary` → compaction block with the checkpoint text; `mask` → transcript line; its requests count in `usage` |
| `model`, `effort`, `images_omitted` | transcript line |
| `late_cost` | replaces that request's cost in `usage` |
| `title` | title (the last one wins); its cost counts in `usage` |
| `task_end` | `canceled`/`error` → system note; `kept` + `reason` → note; `patch` (diff blob) and `untracked` → changed files; `head` moving from the prompt's `head` → `commits` (`git log` in the chat's folder, read-only) |

`github` / `github_write` tool calls with a `number` become pull request (or, for `view: issue`, issue) links, using `repository` or the session's GitHub remote.

## Built-in alternative

`mca sessions show <id>` prints a saved chat. mca already replaces provider keys with `[redacted]` in its own files.
