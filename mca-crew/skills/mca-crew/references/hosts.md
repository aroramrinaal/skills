# Host notes

How to run the relay from each agent. Read your agent's section before the first run. Every agent needs the same three things: run relay commands outside its sandbox, keep each command within its shell tool's time limit, and know where the skill is installed.

| Host | Install folder (global) | Per-command limit | Start and wait with | If still running |
|---|---|---|---|---|
| Claude Code | `~/.claude/skills/mca-crew` or the plugin | 2 min by default, up to 10 min | `run --wait 540` with Bash `timeout: 600000` | `status <run_id> --wait 540` |
| Codex | `~/.agents/skills/mca-crew` | 10 s unless you raise `timeout_ms` | `run --wait 240` with `timeout_ms: 300000` | `status <run_id> --wait 240` |
| Antigravity | `~/.gemini/config/skills/mca-crew` | 10 s, then the command continues asynchronously | `run --wait 60`, then `command_status` | `status <run_id> --wait 60` |
| mca | `~/.agents/skills/mca-crew` | 60 s, then the process group is killed | `run --wait 45` | `status <run_id> --wait 45` |
| Anything else | see below | check your shell tool | `run --wait 50` | `status <run_id> --wait 50` |

`run --wait` runs mca in a background worker that detaches into its own process group and session, so it keeps running when a shell tool kills or abandons the command that started it. The wait returns as soon as the run finishes, so a long wait costs nothing when the run is fast.

Every host needs the provider's API key (for example `OPENROUTER_API_KEY`) in the environment its shell commands get; `preflight` lists which keys are missing. mca never receives the host's own control variables (`CLAUDECODE`, `CLAUDE_CODE_*`, `ANTIGRAVITY_CSRF_TOKEN`, `ANTIGRAVITY_LS_ADDRESS`) or an outer mca's session variables.

## Claude Code

Covers the CLI, the desktop app and IDE extensions.

- **Install.** As a plugin (`/plugin install mca-crew@aroramrinaal-skills`) or linked into `~/.claude/skills/` by the repository's `install.sh`. A project can also keep it in `.claude/skills/`.
- **Sandbox.** If Bash sandboxing is on, run relay commands with the sandbox disabled for that call (`dangerouslyDisableSandbox: true`), because mca needs the network and its config. The user may be asked to approve each one; an allow rule for `python3 <skill-dir>/scripts/relay.py *` stops the prompts. Don't add rules yourself.
- **Time.** The Bash tool stops a command after 120 s unless you pass a larger `timeout` (up to 600000 ms). Pass `timeout: 600000` and use `run --wait 540`.
- **Worktrees.** Implementation worktrees live in `~/.mca-crew/worktrees/`, outside the project. Reading or testing there may need an extra permission.
- **Chat id.** `CLAUDE_CODE_SESSION_ID`. `list --current` shows this session's runs.

## Codex

Covers the Codex CLI, desktop app and IDE extension.

- **Install.** Codex reads `~/.agents/skills/` (and `~/.codex/skills/`, plus `.agents/skills/` in a repository). The user can invoke the skill with `$mca-crew`.
- **Sandbox.** Codex's sandbox blocks network access and writes outside the workspace, so mca can't reach its provider or `~/.mca-crew` from inside it. Run each relay command with `sandbox_permissions: "require_escalated"` and a one-line `justification`, for example "mca-crew relay: runs mca, which needs network, its config and ~/.mca-crew". If escalation is refused, stop and tell the user.
- **Time.** A shell command stops after 10 s unless you pass a larger `timeout_ms`. Give every relay command `timeout_ms` at least 60 s longer than its `--wait`.
- **Worktrees.** Reading the diff and rerunning checks in `~/.mca-crew/worktrees/` also needs `require_escalated`.
- **Chat id.** `CODEX_THREAD_ID`.

## Antigravity

Covers the Antigravity desktop app and the Antigravity CLI.

- **Install.** Global skills live in `~/.gemini/config/skills/`; a project's skills live in `.agents/skills/`. Antigravity does not read `~/.agents/skills/`.
- **Sandbox.** The terminal sandbox has no network and can't write to `~/.mca-crew`. Set `BypassSandbox` on each `run_command` that runs the relay, and run the relay command by itself. Under the Default permission preset the user approves each unsandboxed command; they can choose "always allow" for commands that start with `python3 <skill-dir>/scripts/relay.py`. Don't add rules yourself.
- **Brief.** Write the brief to a file with your file tool and pass `--brief <path>` instead of a heredoc.
- **Worktrees.** Inspecting `~/.mca-crew/worktrees/` with `git -C <worktree> diff` and rerunning checks there also needs `BypassSandbox`.
- **Time.** `run_command` waits at most 10 s (`WaitMsBeforeAsync`); collect longer commands with `command_status`. Use `run --wait 60`, then `status <run_id> --wait 60`.
- **Chat id.** `ANTIGRAVITY_CONVERSATION_ID`.

## mca (minimal-coding-agent)

- **When.** Only when the user explicitly asks you to delegate to another mca session, for example to run a different model in parallel or to work in a separate worktree. The worker gets `MCA_CREW_DEPTH=1`, and the relay refuses runs at `MCA_CREW_MAX_DEPTH` (default 1), so a worker can't start workers.
- **Install.** mca finds skills in `~/.agents/skills/`, `~/.claude/skills/`, `~/.codex/skills/`, the Antigravity and OpenCode skill folders, a repository's `.agents/skills/` and `.claude/skills/`, and `MCA_SKILLS_DIR`. The `skill` tool returns the skill's `base_dir`: that is `<skill-dir>`.
- **Mode.** The relay needs `bash`, so run it in Build mode. Ask the user to switch if needed.
- **Sandbox.** If your own session runs with `--sandbox`, relay commands can't reach the network; ask the user to run without it.
- **Time.** `bash` kills a command's process group after 60 s. Keep every `--wait` at 45 or less.
- **Chat id.** `MCA_SESSION_ID`, set while mca records the session. The relay never passes it to the worker.

## Other Agent Skills hosts

Gemini CLI, OpenCode, Cursor, Pi and similar agents work the same way:

- Install the skill where the agent looks for global skills (for example `~/.gemini/skills/` for Gemini CLI or `~/.config/opencode/skills/` for OpenCode), or in the project's `.agents/skills/`.
- If the agent runs shell commands in a sandbox, request unsandboxed execution for relay commands only. If it can't grant network and home-folder access, stop and tell the user.
- If you don't know your shell tool's time limit, use `run --wait 50` and poll with `status --wait 50`.
- **Chat id.** `list --current` needs one. Pi sets `PI_SESSION_ID`, and recent OpenCode 2 releases set `OPENCODE_SESSION_ID`. OpenCode 1.x (`OPENCODE=1`), Gemini CLI (`GEMINI_CLI=1`) and Cursor's CLI (`CURSOR_AGENT=1`) only show that they are running, so their runs are named but `list --current` can't filter by chat.

## How the host is chosen

The host goes into the run record, the mca session's title and its labels. In order:

1. `MCA_CREW_HOST`, with `MCA_CREW_HOST_SESSION` as the chat id.
2. The one agent whose variables are set. If `--host` names another, it is ignored and a note says so.
3. `--host`, when no agent or several are detected (for example Claude Code started from Codex, which inherits Codex's variables). The chat id comes from that agent's own variables, and `also_detected` lists the others.
4. Without `--host`, the first match among several, with a note.

`CURSOR_TRACE_ID` only suggests a Cursor terminal, where any agent may be running, so it counts only when neither another agent's variables nor `--host` name the caller.

## Your own agent harness

A custom harness can run this skill if it:

1. Discovers skills by the Agent Skills convention (for example by scanning `~/.agents/skills/`) and gives the model the skill folder's absolute path.
2. Has a shell tool that can run `python3` with network access and the user's home folder, keeping `HOME`, `PATH` and the provider keys so `mca` finds its config.
3. Either lets a command run for `--timeout` plus a minute, or lets the model poll, as above.

To label runs from another harness, set `MCA_CREW_HOST=<agent-name>` (lowercase letters, digits, `.`, `_`, `-`) and `MCA_CREW_HOST_SESSION=<chat id>` in the shell tool's environment. `--host <agent-name>` also works, but carries no chat id for an agent the relay doesn't know.

Other settings: `MCA_CREW_BIN` (a specific mca executable), `MCA_CREW_CONFIG` (an mca deployment config for every run), `MCA_CREW_DATA_DIR` (keep worker sessions in their own `MCA_DATA_DIR`), `MCA_CREW_HOME` (the state folder).
