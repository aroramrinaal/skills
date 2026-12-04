---
name: session-takeout
description: >-
  Exports a coding-agent chat (the current one by default, or any past one by id or title) from Claude Code,
  Codex, OpenCode, Antigravity, Pi, or mca into a tidy folder: a conversation-only Markdown file, a full transcript
  with tool calls and results, metadata, a verbatim raw copy, and an agent-written SUMMARY.md. Secrets are
  redacted from the Markdown by default. Use when the user asks to export, save, archive, back up, download,
  hand off, or share a chat, session, conversation, thread, or transcript, or to save chat history to the
  Desktop or a folder. Do NOT use for exporting code, git history, or app data unrelated to agent chats.
license: MIT
compatibility: Claude Code, Codex, OpenCode, Antigravity, Pi, and mca on macOS or Linux. Requires Python 3.10+; archived Codex chats also need the zstd CLI or Python 3.14+.
metadata:
  author: aroramrinaal
  version: "0.2.0"
---

# Session Takeout

Turn a coding-agent chat into a folder a person can read, keep, and share.

`<skill-dir>` is this `SKILL.md` file's directory; resolve relative paths from it.

## Hard Rules

1. **Read-only on agent storage.** Never edit, move, or delete anything under `~/.claude`, `~/.codex`, `~/.local/share/opencode`, `~/.gemini/antigravity`, `~/.pi`, or `~/.local/share/mca`. The script only reads (SQLite stores are snapshotted to a temp copy first).
2. **Never upload.** The export stays on this machine. Do not post it, gist it, or attach it anywhere unless the user explicitly asks in a later message.
3. **Never guess between chats.** If the script reports several matches, show the candidates and ask the user which one.
4. **Keep secrets out of the summary.** Redaction covers the Markdown the script writes, and the `summary` command redacts `SUMMARY.md` the same way; still, never paste tokens, keys, or passwords into it. `raw/` is a verbatim copy, so warn the user if the result shows redactions.

## Workflow

### 1. Work out what to export

- "Export this chat" (or nothing specific) → the **current** chat. Run no lookup first.
- A chat named by id or title → pass `--session <id>` or `--title "<words>"`.
- "Which chats do I have?" → `python3 "<skill-dir>/scripts/takeout.py" list [--agent <name>] [--query <text>]`.
- A destination the user names → pass it as `--dest <parent-folder>`. Otherwise the default is `~/Desktop/Agent Sessions/` (or `~/Agent Sessions/` when there is no Desktop).

### 2. Run the export

```bash
python3 "<skill-dir>/scripts/takeout.py" export
```

Add `--session`, `--title`, `--agent`, or `--dest` as needed. The script prints JSON with the folder, file paths, the counts, the redaction counts, `detection`, `for_summary` (step 3), `summary_command`, and `refresh_command`.

How the chat was found (`detection` in the output):

| Value | Meaning |
|---|---|
| `env:<VAR>` | The agent told us its own chat id. Exact. |
| `marker` | Found by the marker fallback (below). Exact. |
| `explicit-id` / `title-match` | You passed `--session` / `--title`. |
| `newest-in-folder` | Best guess: the most recently active chat for this folder. Tell the user which title was exported. |

If the script says it **cannot tell which agent is running**, re-run with `--agent claude-code|codex|opencode|antigravity|pi|mca` naming the agent you are running in.

If you need an exact match and the result was `newest-in-folder`, use the **marker fallback**, as two separate shell commands:

```bash
python3 "<skill-dir>/scripts/takeout.py" marker            # prints takeout-marker-…
python3 "<skill-dir>/scripts/takeout.py" export --marker <that-marker>
```

The first command's output is written into this chat's own log, so the second command can find the chat by that marker.

Other options: `--no-redact` (only when the user asks), `--no-raw`, `--max-tool-chars N` (default 8000, `0` = no limit). Re-exporting the same chat refreshes its existing folder in place (renamed if the chat's title changed); replace the `SUMMARY.md` already there.

### 3. Write `SUMMARY.md`

`for_summary` in the export's output holds the facts the summary needs:

- `header`: the line that goes under the title (agent, session, folder, local dates)
- `links`: pages fetched, URLs in prompts and replies, and pull requests read through tools, each with `via`
- `changed_files` and `commits`: what the chat changed, from the agent's own records and its file-writing tool calls
- `usage`: requests, tokens, and cost, when the agent records them

For the **current** chat, read nothing from the export folder: use this conversation plus `for_summary`. For any **other** chat, read `conversation-only.md` first, and the transcript only where you need detail.

Write the file by piping it to `summary_command` from the output, with a quoted heredoc:

```bash
<summary_command> <<'EOF'
# <chat title>
…
EOF
```

It writes `SUMMARY.md` into the export folder, redacts secrets, and records it in `metadata.json`. It works even when your file tools are limited to the workspace. Don't read the file back; the command's JSON output confirms what it wrote. Use these sections, leaving out any that would be empty:

```markdown
# <chat title>

<for_summary.header>

## Goal
## What happened
(numbered, in order; one line per meaningful step)
## Decisions and why
## Files and commits
(changed_files and commits, plus commits or PRs named in the chat)
## Links
(the useful entries from links, each with a few words on what it is)
## Open items
## User preferences worth remembering
```

Keep it factual and short; quote nothing that looks like a secret.

### 4. Report back

Tell the user, briefly:

- the folder path, and what is inside it (`SUMMARY.md`, `conversation-only.md`, `transcript-with-tool-logs.md`, `metadata.json`, and `raw/`, which holds the agent's original log plus any side files such as sub-agent logs)
- how the chat was found, when it was not `env:` (say which title was picked)
- how many secrets were redacted, and that `raw/` keeps the originals verbatim
- that the export is a snapshot from when the script ran: the export step itself and this final reply may be missing, and running `refresh_command` later (it is safe to run from any terminal) refreshes the same folder and keeps `SUMMARY.md`

## Agent notes

Where each agent stores chats, how the id is exposed, and the format quirks: [Claude Code](references/claude-code.md), [Codex](references/codex.md), [OpenCode](references/opencode.md), [Antigravity](references/antigravity.md), [Pi](references/pi.md), [mca](references/mca.md). Read the relevant one only when an export fails or looks wrong.
