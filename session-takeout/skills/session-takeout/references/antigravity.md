# Antigravity

## Where chats live

Under `~/.gemini/antigravity/` (`ANTIGRAVITY_DATA_DIR` overrides it, for testing):

- `conversations/<conversation-id>.db`: one SQLite file per chat, often with `-wal`/`-shm` while the app is open
- `conversation_summaries.db` → `conversation_summaries` (title, preview, `workspace_uris` JSON, `last_modified_time`, `parent_conversation_id` for browser/sub-agent chats). It also has an FTS table holding plain user/agent text.
- `brain/<conversation-id>/`: the agent's Markdown artifacts (task lists, plans, walkthroughs) plus `.system_generated/steps/<n>/output.txt` tool outputs

**Live chats keep their newest steps in the WAL.** Opening the `.db` alone (or with `immutable=1`) misses them, so the exporter copies db + wal + shm and reads the copy.

## Current chat id

`ANTIGRAVITY_CONVERSATION_ID` is set in the agent's terminal and equals the `.db` filename (verified live). `ANTIGRAVITY_PROJECT_ID` is set too (`outside-of-project` when no project is open).

## Format

Table `steps(idx, step_type, step_payload BLOB, …)`. Payloads are protobuf without a published schema; they are not encrypted. Field paths used:

| `step_type` | Meaning | Text at |
|---|---|---|
| 14 | user message | `19.2` |
| 15 | model turn | `20.1` reply, `20.3` thinking |
| 132 | tool call | `5.4.2` name, `5.4.3` JSON args, `<n>.2.1` output (usually `140.2.1`) |
| 101 | system / sub-agent message | `114.1` |
| 23 | context compaction | `30.5` |
| 17 | model error | `24.3.2` |

Every step's creation time is a `google.protobuf.Timestamp` at `5.1`. Tool names seen: `run_command`, `read_file`, `edit_file`, `write_file`, `webview_browser`, `search_web`, `invoke_subagent`, `send_message`, `generate_image`, `manage_task`, MCP tools.

If an Antigravity update moves these fields, the export comes out with missing messages rather than crashing. The conversation text still exists in the FTS table of `conversation_summaries.db` as a fallback.

## Built-in alternative

None for export.
