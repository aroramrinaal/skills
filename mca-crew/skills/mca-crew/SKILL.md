---
name: mca-crew
description: >-
  Hands codebase exploration, web research, code review or a bounded implementation to a cheaper model
  running in a local headless Minimal Coding Agent (mca) session, so the calling agent spends few tokens
  of its own, then checks the result. Works with any provider and model in the user's mca config
  (OpenRouter, DeepSeek, Fireworks and others); a loose name like "deepseek", "glm" or "kimi" is enough.
  Reviews and scouting are read-only; implementation happens in a separate git worktree. Use when the
  user invokes mca-crew, asks to delegate or offload work to mca, a subagent, a worker or a cheaper
  model, wants a second opinion from another model family, or wants mca to explore, research, review or
  implement while you check it. Do NOT use for work the user wants you to do directly, for small edits
  faster to do yourself, or, when you are mca, unless the user explicitly asks you to delegate.
license: MIT
compatibility: For Claude Code, Codex, Antigravity, Gemini CLI, OpenCode, Cursor, Pi, mca, or any Agent Skills host with a shell tool, on macOS or Linux. Requires mca with headless schema 1 (mca info --json), a provider API key in the environment, Python 3.10+, git and ps. Relay commands need network and access to mca's config and sessions, which sandboxed hosts must grant.
metadata:
  author: aroramrinaal
  version: "0.5.0"
---

# MCA Crew

The point is to spend fewer of your own tokens. mca, a cheaper worker model, does the reading, searching and editing. You turn the user's request into one relay call, wait for it, then check only what you will act on. Don't explore the code yourself first to write a better brief: that's the worker's job.

`<skill-dir>` is this file's directory; use its absolute path. Every mca call goes through `<skill-dir>/scripts/relay.py`. Don't build `mca run` commands yourself. If you are mca, use this skill only when the user explicitly asks you to delegate.

## 1. Read the user's prompt as the request

The user writes in plain words, not flags. Translate:

- **Model.** A model or provider word, right after the skill name or anywhere in the prompt ("deepseek", "on glm", "use kimi"), goes to `--model` as written. The relay resolves loose names and tells you what ran. With no name, leave `--model` out.
- **Effort and cost.** If the model lacks the effort the user asked for, use the nearest lower level it has, never a higher one, and say so. Set `--max-cost` on a pricier pay-as-you-go model.
- **Delegated parts.** "Subagent", "worker", "scout", "have mca/the cheap model…" mark the parts to delegate. Do the rest yourself, using the worker's answer.
- **Mode**, from the verb:

| The user wants to… | Mode | Add |
|---|---|---|
| explore, find, locate, trace, map, understand, "where do we touch…" | `scout` (default, read-only) | |
| research docs, libraries, the web | `scout` | `--web` |
| review, audit, hunt bugs, get a second opinion | `review` (read-only) | |
| fix, implement, add, refactor | `implement` | `--worktree <short-name>`, `--allow "<check> *"` |

- **Several independent asks** become several runs started together.

## 2. Run it: one command

```bash
python3 "<skill-dir>/scripts/relay.py" run --host <agent> --name "<2-4 words>" --mode <mode> --cwd "<repo>" --model <word> --wait <secs> --brief - <<'EOF'
<brief>
EOF
```

- `--host`: the agent you are actually running in, by its id in the table below. Don't copy one from an example.
- `--name`: what the task is about, such as "rate limit scan". The user sees both in mca's session list.

`--wait` starts the run and waits for it in the same call. If it comes back still `running`, call `relay.py status <run_id> --wait <secs>`. For parallel runs, start each with `--background` instead of `--wait` and its own `--name`, then `relay.py status <id1> <id2> --wait <secs>`.

| Your agent | `--host` | Run relay commands | `--wait` |
|---|---|---|---|
| Claude Code | `claude-code` | Bash with `timeout: 600000`; `dangerouslyDisableSandbox: true` if Bash is sandboxed | 540 |
| Codex | `codex` | `sandbox_permissions: "require_escalated"`, `timeout_ms` 60000 above the wait | 240 |
| Antigravity | `antigravity` | `BypassSandbox`; brief in a file (`--brief <path>`); collect with `command_status` | 60 |
| mca | `mca` | Build mode `bash` | 45 |
| Other | `gemini-cli`, `opencode`, `cursor`, `pi`, or your own name in that style | unsandboxed shell (it needs network, mca's config, `~/.mca-crew`) | 50 |

Details for each agent: [references/hosts.md](references/hosts.md).

## 3. Write a short brief

mca can't see this chat, and runs bare (no `AGENTS.md`/`CLAUDE.md`; say "follow AGENTS.md" if it matters). Write 3 to 10 lines:

- The ask, in the user's words, plus what they want back. For scout: "List each relevant file:line with one line on why. Answer the question in the summary."
- What you already know: paths, names, constraints. Don't go looking for more.
- For implement: the acceptance check written exactly as mca should run it, matched by an `--allow` pattern that names the check (`--allow "python3 -m unittest *"`, `--allow "npm test *"`). The relay refuses bare interpreters and shells like `python3 *`.

## 4. Read the result

Commands print a short JSON view:
- `status`: `completed` means the run ended with a report, not that the report is right.
- `model` and `cost`.
- `claimed`: mca's `summary`, `findings` (`file`, `line`, `detail`), `changed_files`, `checks`, `open_issues`.
- `flags`: things you must not miss, such as denied commands, a limit that ended the run, `evidence:` lines where mca's own activity log contradicts its report, or a read-only violation.
- `worktree` (implement runs).
- `record`: the run folder.

`--full` prints the whole record. Failures are `error`, `timed_out`, `interrupted` and `mca_unavailable`; report them and the `flags`. If the failure is about mca, keys or the model, run `relay.py preflight` or `relay.py models --ready-only` and tell the user.

`run --wait` and `status` already include the final report, so don't call `messages` after them by habit. To read a worker's chat, run `relay.py messages <run_id or ses_…>` for a numbered outline, then pick only what you need: `relay.py messages <run_id or ses_…> 5`, or `last`, `last-1`, `2..4`. Odd numbers are prompts, even ones final responses. It leaves out `flags`, so check those with `status` before acting on a result. Never open session files or raw output for this. Details: [references/options.md](references/options.md#messages-read-a-workers-chat).

## 5. Check in proportion

- **Scout:** open only the locations you'll act on next, at the cited lines. Don't repeat the search. Drop what doesn't hold up.
- **Review:** open each cited line before passing a finding on.
- **Implement:** read `git -C <worktree> diff <base>` and rerun the check yourself. Then record your verdict: `relay.py verify <run_id> --verdict confirmed|partial|rejected --check "passed=<cmd>"`.
- An `evidence:` flag means a claim is false or unsupported. Say so.

## Follow-ups

- **Same model:** `relay.py run --resume <run_id> --host <agent> --wait <secs> --brief -` continues the same session, folder, mode and name; send only what changed.
- **Different model, implement:** `relay.py run --reuse-worktree <run_id> --host <agent> --name "<2-4 words>" --model <word> --wait <secs> --brief -` starts a fresh session on top of the uncommitted work. Write a self-contained brief and pass `--allow` and limits again: nothing is inherited.
- **Different model, scout or review:** a new run with the same `--cwd`.
- `--resume <run_id> --fork --model <word>` only when the new model really needs the old conversation: it rereads all of it at full price, and the relay refuses large ones.

Every other flag (limits, `--sandbox`, `--deny`, `--add-dir`, `--attach`) is in [references/options.md](references/options.md). The brief template and every record field are in [references/task-contract.md](references/task-contract.md).

## Report to the user

Say which mode and model ran and what it cost, then what mca said and what you confirmed, kept apart. For implement runs, give the worktree path and branch. Be brief.

## Rules

- Don't commit, push, merge or remove the worktree unless the user asks.
- Never widen permissions to get past a denial. Rerun with a specific `--allow` for a command the task needs.
- One task per run.
