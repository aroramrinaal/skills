# mockup-first

An open [Agent Skill](https://agentskills.io/specification) that gives coding agents a disciplined **in-situ, design-before-code** workflow: inspect the real project and surrounding page first, mount 2–3 genuinely distinct visual options **in place** inside a faithful slice of the app (never floating in a void), keep the git working tree untouched, iterate quickly, and edit code **only** after you pick a direction.

Works across desktop agents with native in-chat visualization surfaces (**Claude Code**, **Codex**, **Antigravity**, **Cursor**) and terminal/CLI agents (**Codex CLI**, **Gemini CLI**, **OpenCode**, **Claude Code CLI**, **`mca`**, and headless/Plan-mode sessions) via a zero-server self-contained HTML fallback.

## Why this skill exists

Modern desktop coding agents already ship strong visual renderers — what they lack is **workflow discipline** and **in-situ grounding**:

- They jump straight into editing tracked files instead of letting you compare directions first.
- When asked to mock up a component, they render floating isolated cards on a blank backdrop — detached from the surrounding page section, container width, neighboring elements, spacing rhythm, and live motion.
- Some built-in mockup guides even advise *not* inspecting the project, producing generic mockups that ignore your real design tokens and copy.
- Terminal coding agents and headless sessions have no built-in way to present interactive visual options without polluting the repository.

`mockup-first` fixes all four without cramping the model's visual creativity:
- **`scripts/inspect_context.py`** extracts real CSS variables (light & dark), fonts, Tailwind/layout widths, chrome files, and the **parent pages where a target component mounts** in one read-only call — and can crop/encode live app screenshots into compact `data:` URIs for in-situ compositing.
- **Native-first handoffs** route cleanly into Claude Code `show_widget`/`Artifact`, Codex `visualize` (`.viz-carousel` + `Tweak`), Antigravity `generative_ui` (`<agent-embed>` / side-pane), and Cursor `visualize` (`<cursor-content>`).
- **Zero-server HTML fallback** (`scripts/present.py` + `assets/gallery-shell.html`) mounts options inside a shared surrounding page slice (`In Page` / `Isolated` toggle, `Current` baseline, responsive widths, zoom, animation speed + `Replay`, and 1-click "Copy my pick") written outside the repo (`~/.cache/mockup-first/...`).
- **Deterministic repo guard** (`scripts/guard.py`) fingerprints git state before and after every mockup round to prove zero working-tree drift on both clean and dirty branches.

## Package layout

Follows the [Agent Skills open standard](https://agentskills.io/specification) inside the [`aroramrinaal/skills`](../README.md) monorepo:

```text
mockup-first/
├── .claude-plugin/
│   └── plugin.json                    # Claude Code plugin manifest
├── README.md
├── LICENSE
├── test/
│   └── test_scripts.py                # Automated tests for scripts, gallery shell, and spec compliance
└── skills/
    └── mockup-first/                  # Portable Agent Skill package (copied by npx skills)
        ├── SKILL.md                   # Core in-situ workflow, hard rules, and host routing
        ├── agents/
        │   └── openai.yaml            # Codex UI metadata
        ├── references/
        │   ├── craft.md               # In-situ staging & directional craft hints
        │   ├── host-native.md         # Handoff contracts for Claude, Codex, Antigravity, Cursor
        │   └── host-fallback.md       # Self-contained HTML & headless/Plan-mode contracts
        ├── assets/
        │   └── gallery-shell.html     # Optional zero-CDN HTML gallery with In-Page/Isolated framing
        └── scripts/
            ├── guard.py               # Snapshot & verify zero git working-tree delta
            ├── inspect_context.py     # Read-only theme/layout/mount scanner & screenshot data-URI encoder
            └── present.py             # Write external HTML to cache, open browser, print OSC 8 link
```

## Installation

### 1. Via Skills CLI (Codex, Cursor, Antigravity, Gemini CLI, OpenCode, Claude Code)

```bash
npx skills add aroramrinaal/skills --skill mockup-first -g
```

### 2. Via Claude Code Plugin Marketplace

```text
/plugin marketplace add aroramrinaal/skills
/plugin install mockup-first@aroramrinaal-skills
```

### 3. Local symlink install (recommended when iterating from a clone)

From the monorepo root:

```bash
./scripts/install.sh --skill mockup-first
```

Options:

```bash
./scripts/install.sh --skill mockup-first --verify     # Check symlinks and compile-check bundled scripts
./scripts/install.sh --skill mockup-first --uninstall  # Remove symlinks created by this repo
./scripts/install.sh --skill mockup-first --targets agents,claude,codex
```

### 4. Project-local install (per repository)

Copy or symlink `mockup-first/skills/mockup-first` into `<your-repo>/.agents/skills/mockup-first` (and `.claude/skills/mockup-first` if needed).

## Usage

Ask any design-shaped question naturally — the skill activates automatically on design exploration prompts:

- *"Give me 3 ideas for a 'last updated' footer on my profile README"*
- *"How could we improve this release card in place on the homepage?"*
- *"Mock up options for the hover preview popover before touching code"*
- *"Sketch two layouts for the mobile nav drawer"*

You can also invoke it explicitly where supported (`/skill mockup-first`, `$mockup-first`, `/mockup-first`, or `/mockup-first:mockup-first` when installed via Claude Code's plugin marketplace).

## Running tests

```bash
python3 -m unittest discover -s mockup-first/test -v
```
