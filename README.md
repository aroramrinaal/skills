# skills

Portable [Agent Skills](https://agentskills.io/specification) and plugins by [@aroramrinaal](https://github.com/aroramrinaal).

Every skill in this repository is packaged as a pure `agentskills.io` payload (`SKILL.md` plus optional `scripts/`, `references/`, `assets/`, and `agents/openai.yaml` for Codex) so it works across **Claude Code**, **Codex**, **Cursor**, **Antigravity**, **Gemini CLI**, **OpenCode**, **`mca`**, and any other Agent Skills harness — while also exposing a native Claude Code plugin marketplace from the same repo.

## Available Skills

| Skill | Category | Description | Docs |
|---|---|---|---|
| `mockup-first` | Design & UI | Explores 2–3 visual UI mockup options staged *in situ* inside the real app before any code is edited, keeping the repo untouched until you pick one. | [README](mockup-first/README.md) · [SKILL.md](mockup-first/skills/mockup-first/SKILL.md) |
| `session-takeout` | Agent Workflow | Exports the current (or any past) Claude Code, Codex, OpenCode, Antigravity, Pi, or mca chat into a folder with a readable conversation, full tool-log transcript, raw copy, and summary, redacting secrets by default. | [README](session-takeout/README.md) · [SKILL.md](session-takeout/skills/session-takeout/SKILL.md) |
| `claude-crew` | Agent Workflow | Lets Codex, Antigravity, mca, or any other agent hand a bounded review or implementation task to a local Claude Code session (implementation in its own git worktree), then verify the result before reporting. Not for Claude Code itself. | [README](claude-crew/README.md) · [SKILL.md](claude-crew/skills/claude-crew/SKILL.md) |
| `mca-crew` | Agent Workflow | Lets Claude Code, Codex, Antigravity, or any other agent hand a bounded review or implementation task to a local headless Minimal Coding Agent (`mca`) session on any configured provider and model (implementation in its own git worktree), then verify the result before reporting. | [README](mca-crew/README.md) · [SKILL.md](mca-crew/skills/mca-crew/SKILL.md) |

## Install

### 1. Universal CLI (`npx skills`) — Codex, Cursor, Antigravity, Gemini CLI, OpenCode, Claude Code

Browse and pick interactively:

```bash
npx skills add aroramrinaal/skills
```

Or install a specific skill globally:

```bash
npx skills add aroramrinaal/skills --skill mockup-first -g
npx skills add aroramrinaal/skills --skill session-takeout -g
npx skills add aroramrinaal/skills --skill claude-crew -g -a codex antigravity
npx skills add aroramrinaal/skills --skill mca-crew -g
```

Update installed skills later with `npx skills update`.

### 2. Claude Code Plugin Marketplace (`/plugin`)

Add the marketplace once, then install only the packages you want (`claude-crew` delegates *to* Claude Code, so it is not offered here):

```text
/plugin marketplace add aroramrinaal/skills
/plugin install mockup-first@aroramrinaal-skills
/plugin install session-takeout@aroramrinaal-skills
/plugin install mca-crew@aroramrinaal-skills
```

Or from a shell:

```bash
claude plugin marketplace add aroramrinaal/skills
claude plugin install mockup-first@aroramrinaal-skills
claude plugin install session-takeout@aroramrinaal-skills
claude plugin install mca-crew@aroramrinaal-skills
```

Update later with `/plugin marketplace update aroramrinaal-skills`.

### 3. Local symlink install (recommended when iterating from a clone)

```bash
git clone https://github.com/aroramrinaal/skills.git ~/skills
cd ~/skills
./scripts/install.sh
```

By default, `./scripts/install.sh` symlinks every skill in the monorepo into `~/.agents/skills` (read by Codex, `mca`, and universal Agent Skills hosts), `~/.claude/skills`, `~/.codex/skills`, `~/.cursor/skills`, `~/.config/opencode/skills`, `~/.gemini/skills` (Gemini CLI), and `~/.gemini/config/skills` (Antigravity, which does not read `~/.agents/skills`). Packages without `.claude-plugin/plugin.json`, such as `claude-crew`, are never linked into `~/.claude/skills`.

> Note: If you previously installed a skill via `npx skills add -g` (which creates a real directory under `~/.agents/skills/<name>`), remove it with `npx skills remove <name> -g` before switching to local symlinks.

```bash
./scripts/install.sh --skill mockup-first          # Link one skill
./scripts/install.sh --verify                      # Verify symlinks and compile-check bundled scripts
./scripts/install.sh --force                       # Replace symlinks pointing to older checkouts
./scripts/install.sh --uninstall                   # Remove symlinks pointing to this repo
./scripts/install.sh --targets agents,claude,codex # Limit to specific agent directories
```

## Repository Layout

Each top-level package owns its docs, tests, and optional `.claude-plugin/plugin.json`, while the runtime payload lives cleanly inside `<package>/skills/<skill-name>/`. That way `npx skills` copies only the pure `agentskills.io` skill directory (never `tests/` or `.claude-plugin/`), and Claude Code loads each package directly from `.claude-plugin/marketplace.json`. A package without `.claude-plugin/` (such as `claude-crew`) is Agent Skills-only: it has no marketplace entry and is not installed into Claude Code.

```text
skills/
├── .claude-plugin/
│   └── marketplace.json            # Root Claude Code plugin catalog
├── .github/
│   └── workflows/
│       └── ci.yml                  # Monorepo spec validation + per-package test runner
├── skills.sh.json                  # skills.sh search paths and groupings
├── scripts/
│   ├── install.sh                  # Multi-agent local symlink installer
│   └── validate_monorepo.py        # Spec & manifest validator
├── session-takeout/                # Chat export skill package (same layout as below)
├── claude-crew/                    # Delegate-to-Claude-Code package (no .claude-plugin/: not a Claude Code plugin)
├── mca-crew/                       # Delegate-to-mca package (also a Claude Code plugin)
└── mockup-first/                   # Self-contained skill package
    ├── .claude-plugin/
    │   └── plugin.json
    ├── README.md
    ├── LICENSE
    ├── test/
    └── skills/
        └── mockup-first/           # Pure agentskills.io payload
            ├── SKILL.md
            ├── agents/
            ├── assets/
            ├── references/
            └── scripts/
```

## Validation & Tests

```bash
python3 scripts/validate_monorepo.py
python3 -m unittest discover -s mockup-first/test -v
python3 -m unittest discover -s session-takeout/test -v
python3 -m unittest discover -s claude-crew/test -v
python3 -m unittest discover -s mca-crew/test -v
```

CI also cross-checks every skill with the official [Agent Skills reference validator](https://github.com/agentskills/agentskills/tree/main/skills-ref) (`skills-ref`, pinned and hash-locked in [`.github/requirements/skills-ref.txt`](.github/requirements/skills-ref.txt)). It needs Python 3.11+, and the PyPI release installs the command as `agentskills`:

```bash
python3 -m venv .venv-skills-ref
.venv-skills-ref/bin/pip install --require-hashes --no-deps -r .github/requirements/skills-ref.txt
.venv-skills-ref/bin/agentskills validate mockup-first/skills/mockup-first
.venv-skills-ref/bin/agentskills validate session-takeout/skills/session-takeout
.venv-skills-ref/bin/agentskills validate claude-crew/skills/claude-crew
.venv-skills-ref/bin/agentskills validate mca-crew/skills/mca-crew
```

With Claude Code installed, you can also validate the marketplace and plugin manifests directly:

```bash
claude plugin validate .
claude plugin validate ./mockup-first
claude plugin validate ./session-takeout
claude plugin validate ./mca-crew
```

## Versioning & Caching

Packages that declare `"version"` in `<package>/.claude-plugin/plugin.json` are cached by Claude Code until that version string is bumped — always bump `plugin.json` `version` and `SKILL.md` `metadata.version` together (validated by `scripts/validate_monorepo.py`), or omit `"version"` in `plugin.json` for fast-moving WIP packages so Claude Code auto-versions by git commit SHA. Never declare `"version"` in both `.claude-plugin/marketplace.json` and `plugin.json`.

## License

[MIT](LICENSE) by default. Packages adapting upstream licensed code should include their own `LICENSE` / `NOTICE` files inside `<package>/skills/<skill-name>/` so `npx skills add` distributes attribution with the skill payload.
