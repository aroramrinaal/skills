# Host notes

How to run the relay from each agent. Read your agent's section before the first run. Every agent needs the same three things: run relay commands outside its sandbox, keep each command within its shell tool's time limit, and know where the skill is installed.

| Host | Install folder (global) | Per-command limit | Start with | Then poll with |
|---|---|---|---|---|
| Codex | `~/.agents/skills/claude-crew` | 10 s unless you raise `timeout_ms` | `run --background` | `status <run_id> --wait 240` and `timeout_ms: 300000` |
| Antigravity | `~/.gemini/config/skills/claude-crew` | 10 s, then the command continues asynchronously | `run --background` | `status <run_id> --wait 60`, then `command_status` |
| mca | `~/.agents/skills/claude-crew` | 60 s, then the process group is killed | `run --background` | `status <run_id> --wait 45` |
| Anything else | see below | check your shell tool | `run --background` | `status <run_id> --wait 50` |

The background worker detaches into its own process group and session, so it keeps running when a shell tool kills or abandons the command that started it. `status --wait` returns as soon as the run finishes, so a long wait costs nothing when the run is fast.

## Codex

Covers the Codex CLI, desktop app and IDE extension.

- **Install.** Codex reads `~/.agents/skills/` (and `~/.codex/skills/`, plus `.agents/skills/` in a repository). The user can invoke the skill with `$claude-crew`.
- **Sandbox.** Codex's sandbox blocks network access and writes outside the workspace, so `claude` can't reach its API, its stored credentials or `~/.claude-crew` from inside it. Run each relay command with `sandbox_permissions: "require_escalated"` and a one-line `justification`, for example "claude-crew relay: runs Claude Code, which needs network, its credentials and ~/.claude-crew". If escalation is refused or the approval policy doesn't allow it, stop and tell the user; don't try to work around it.
- **Time.** A shell command stops after 10 s unless you pass a larger `timeout_ms`. Give every relay command `timeout_ms` at least 60 s longer than its `--wait`.
- **Worktrees.** Implementation worktrees live in `~/.claude-crew/worktrees/`, outside the workspace. Reading the diff and rerunning checks there also needs `require_escalated`; say so in the justification ("claude-crew verify: read and test Claude's worktree").
- **Chat id.** `CODEX_THREAD_ID`. `list --current` shows this thread's runs.

## Antigravity

Covers the Antigravity desktop app and the Antigravity CLI.

- **Install.** Global skills live in `~/.gemini/config/skills/`; a project's skills live in `.agents/skills/`. Antigravity does not read `~/.agents/skills/`.
- **Sandbox.** The terminal sandbox has no network and can't write to `~/.claude-crew` or `~/.claude`. Set `BypassSandbox` on each `run_command` that runs the relay, and run the relay command by itself: Antigravity won't bypass the sandbox for a command chained with steps that must stay inside it. Under the Default permission preset the user approves each unsandboxed command; Auto mode may let it through. To stop the prompts, the user can choose "always allow" for commands that start with `python3 <skill-dir>/scripts/relay.py`, which saves a `command(...)` (or `unsandboxed(...)`) rule. Don't add rules yourself.
- **Brief.** Write the brief to a file with your file tool and pass `--brief <path>` instead of a heredoc.
- **Worktrees.** Implementation worktrees in `~/.claude-crew/worktrees/` are outside the workspace, so reading them with file tools asks the user unless non-workspace reads are allowed. Inspecting them with `git -C <worktree> diff` and rerunning checks there also needs `BypassSandbox`.
- **Time.** `run_command` waits at most 10 s (`WaitMsBeforeAsync`); a longer command keeps running and you collect it with `command_status`. Start runs with `--background`, then run `status <run_id> --wait 60` and read its output with `command_status` if it goes asynchronous.
- **Chat id.** `ANTIGRAVITY_CONVERSATION_ID`. The relay never passes Antigravity's `ANTIGRAVITY_CSRF_TOKEN` or `ANTIGRAVITY_LS_ADDRESS` to Claude.
- **CLI.** The Antigravity CLI (`agy`) uses the same global customization folder, `~/.gemini/config/`. Its sandbox and approval prompts follow `~/.gemini/antigravity-cli/settings.json`; in `--mode=auto` it decides which unsandboxed commands still need approval.

## mca (minimal-coding-agent)

- **Install.** mca finds skills in `~/.agents/skills/`, `~/.claude/skills/`, `~/.codex/skills/`, the Antigravity and OpenCode skill folders, a repository's `.agents/skills/` and `.claude/skills/`, and any folder in `MCA_SKILLS_DIR`. The `skill` tool returns the skill's `base_dir`: that is `<skill-dir>`.
- **Mode.** Plan mode has no `bash` tool, so the relay can only run in Build mode. Ask the user to switch if needed.
- **Sandbox.** None: `bash` runs as the user, so `claude` can reach the network and its credentials. mca's bash permission setting may ask the user to approve each command.
- **Time.** `bash` runs each command in a fresh `bash --noprofile --norc` from the workspace root and kills its whole process group after 60 s. Always start runs with `--background` and keep `--wait` at 45 or less.
- **Chat id.** `MCA_SESSION_ID`, set while mca records the session.

## Other Agent Skills hosts

Gemini CLI, OpenCode, Cursor, Pi and similar agents work the same way:

- Install the skill where the agent looks for global skills (for example `~/.gemini/skills/` for Gemini CLI or `~/.config/opencode/skills/` for OpenCode), or in the project's `.agents/skills/`.
- If the agent runs shell commands in a sandbox, request unsandboxed execution for relay commands only, the way that agent offers it. If it can't grant network and home-folder access, stop and tell the user.
- If you don't know your shell tool's time limit, start with `--background` and poll with `--wait 50`.
- OpenCode sets `OPENCODE_SESSION_ID` and Pi sets `PI_SESSION_ID`, so `list --current` works there.

## Your own agent harness

A custom harness can run this skill if it:

1. Discovers skills by the Agent Skills convention (for example by scanning `~/.agents/skills/`) and gives the model the skill folder's absolute path.
2. Has a shell tool that can run `python3` with the user's network access and home folder, keeping `HOME` and `PATH` so `claude` finds its credentials. A sandboxed shell needs a way to run single commands outside the sandbox.
3. Either lets a command run for `--timeout` plus a minute, or lets the model poll, as above.

Codex, Antigravity, mca, OpenCode and Pi are detected automatically; don't set these variables there. To label runs from another harness, set `CLAUDE_CREW_HOST=<agent-name>` (lowercase letters, digits, `.`, `_`, `-`) and `CLAUDE_CREW_HOST_SESSION=<chat id>` in the shell tool's environment. The record's `host` then names your agent, the worker's instructions mention it, and `list --current` filters by that chat. When several agents' variables are set (for example Codex started from another agent's terminal), the relay records the first match and adds a note; setting `CLAUDE_CREW_HOST` settles it.

## Claude Code

Don't use this skill from Claude Code: use its own subagents and worktrees instead.
