# Codex

Covers the Codex CLI and the Codex desktop app (both write the same rollout files).

## Where chats live

- Active: `~/.codex/sessions/YYYY/MM/DD/rollout-<local-time>-<thread-id>.jsonl` (`CODEX_HOME` overrides `~/.codex`)
- Archived: `~/.codex/archived_sessions/rollout-…-<thread-id>.jsonl.zst` (zstd-compressed). Reading these needs Python 3.14+ (`compression.zstd`) or the `zstd` CLI.
- Titles: `~/.codex/session_index.jsonl` (`{"id", "thread_name", "updated_at"}`; the last line for an id wins)
- Index: `state_<n>.sqlite` → `threads` (id, rollout_path, cwd, title, git info). The exporter doesn't need it, but it is useful for debugging.

## Current chat id

`CODEX_THREAD_ID` and `CODEX_SESSION_ID` (same UUID) are set in every command Codex runs (verified with `codex exec` 0.162).
The UUID is the suffix of the rollout filename.

## Format

One JSON object per line: `{"timestamp", "type", "payload"}`.

| `type` / `payload.type` | Rendered as |
|---|---|
| `session_meta` | cwd, start time, git branch, CLI version |
| `turn_context` | model name |
| `response_item` / `message` role `user` | user turn, unless it's injected context |
| `response_item` / `message` role `assistant` | assistant turn |
| `response_item` / `message` role `developer` | skipped (system prompts) |
| `response_item` / `reasoning` | thinking (from `summary[].text`; `encrypted_content` is never readable) |
| `response_item` / `function_call`, `custom_tool_call`, `local_shell_call`, `web_search_call` | tool call |
| `response_item` / `function_call_output`, `custom_tool_call_output` | tool result |
| `compacted` | context compacted |

Injected "user" messages (`# AGENTS.md instructions…`, `<environment_context>…`, and other whole-message XML-tag blocks) are skipped.
`event_msg` records duplicate the same content for the UI and are ignored.

## Built-in alternative

None that writes a transcript file. `codex resume` only reopens a chat.
