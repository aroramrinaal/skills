# skills

Portable [Agent Skills](https://agentskills.io/specification) and plugins by [@aroramrinaal](https://github.com/aroramrinaal).

Every skill in this repository is packaged as a pure `agentskills.io` payload (`SKILL.md`, `scripts/`, `references/`, `assets/`, `agents/openai.yaml`) so it works across **Claude Code**, **Codex**, **Cursor**, **Antigravity**, **Gemini CLI**, **OpenCode**, **`mca`**, and any other Agent Skills harness — while also exposing a native Claude Code plugin marketplace from the same repo.

## Available Skills

| Skill | Category | Description | Docs |
|---|---|---|---|
| `mockup-first` | Design & UI | Explore 2–3 visual UI mockup options staged *in situ* inside the real app before editing code, keeping the repo untouched until you pick. | [README](mockup-first/README.md) · [SKILL.md](mockup-first/skills/mockup-first/SKILL.md) |

## Install

### 1. Universal CLI (`npx skills`) — Codex, Cursor, Antigravity, Gemini CLI, OpenCode, Claude Code

Browse and pick interactively:

```bash
npx skills add aroramrinaal/skills
```

Or install a specific skill globally:

```bash
npx skills add aroramrinaal/skills --skill mockup-first -g
```

Update installed skills later with `npx skills update`.

### 2. Claude Code Plugin Marketplace (`/plugin`)

Add the marketplace once, then install only the packages you want:

```text
/plugin marketplace add aroramrinaal/skills
/plugin install mockup-first@aroramrinaal-skills
```

Or from a shell:

```bash
claude plugin marketplace add aroramrinaal/skills
claude plugin install mockup-first@aroramrinaal-skills
```

Update later with `/plugin marketplace update aroramrinaal-skills`.

### 3. Local symlink install (recommended when iterating from a clone)

```bash
git clone https://github.com/aroramrinaal/skills.git ~/Developer/open-source/skills
cd ~/Developer/open-source/skills
./scripts/install.sh
```

By default, `./scripts/install.sh` symlinks every skill in the monorepo into `~/.agents/skills`, `~/.claude/skills`, `~/.codex/skills`, `~/.cursor/skills`, `~/.config/opencode/skills`, and `~/.gemini/skills`.

```bash
./scripts/install.sh --skill mockup-first          # Link one skill
./scripts/install.sh --verify                      # Verify symlinks and compile-check bundled scripts
./scripts/install.sh --force                       # Replace symlinks pointing to older checkouts
./scripts/install.sh --uninstall                   # Remove symlinks pointing to this repo
./scripts/install.sh --targets agents,claude,codex # Limit to specific agent directories
```

## Repository Layout

Each top-level package owns its docs, tests, and optional `.claude-plugin/plugin.json`, while the runtime payload lives cleanly inside `<package>/skills/<skill-name>/`. That way `npx skills` copies only the pure `agentskills.io` skill directory (never `tests/` or `.claude-plugin/`), and Claude Code loads each package directly from `.claude-plugin/marketplace.json`.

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
```

With Claude Code installed, you can also validate the marketplace and plugin manifests directly:

```bash
claude plugin validate .
claude plugin validate ./mockup-first
```

## License

[MIT](LICENSE) by default; individual packages may include their own `LICENSE` or `NOTICE` files when adapting upstream work.
