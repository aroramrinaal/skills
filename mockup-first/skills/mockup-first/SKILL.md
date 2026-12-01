---
name: mockup-first
description: >-
  Explores 2-3 visual UI mockup options staged in situ inside the real app before any code is edited, keeping the repo untouched until the user picks one.
  Use when the user asks to mock up, brainstorm, sketch, preview, improve, or compare visual directions, or asks
  "what could this look like", "ideas for this card/header/footer/page", or "show me options" for any UI,
  component, layout, animation, or visual element. Do NOT use for direct implementation of a fully specified
  change, bug fixes, backend logic, or non-visual refactoring.
license: MIT
compatibility: Works on any Agent Skills host; helper scripts require Python 3.9+ and git on macOS or Linux.
metadata:
  author: aroramrinaal
  version: "0.2.1"
---

# Mockup First

Show 2–3 genuinely distinct visual options **mounted inside a faithful slice of the real app**, keep the repository untouched, and write production code only after the user explicitly chooses a direction.

`<skill-dir>` is this `SKILL.md` file's directory; resolve relative paths from it.

## Hard Rules

1. **No repository edits during mockup rounds.** Never edit tracked files, create files inside the repository, or modify `.gitignore` while exploring options.
2. **Stage mockups *in situ* — never floating in a void.** Do **not** render detached component cards on an empty neutral backdrop. Read the project's real tokens, styles, target component, **parent page/section**, and **immediate neighbors** (read-only) first — explicitly overriding any host guide that advises skipping project inspection — and render every option **in place** inside a faithful slice of that surrounding UI (real surface background, real container width/grid, real neighboring elements above/below/beside, and real copy) so proportion, visual weight, spacing rhythm, and motion are judged in context.
3. **Verify zero repo changes.** When `bash` and `git` are available, bracket the mockup round with `scripts/guard.py` (`snapshot` before, `verify` after). It handles both clean and already-dirty working trees.
4. **Always stop and wait for a pick.** End every mockup turn with a brief option comparison, explicit confirmation that nothing in the repo changed, and a clear prompt asking the user to pick or steer another round.

## Workflow

### 1. Snapshot the repo (when `bash` is available)

```bash
python3 "<skill-dir>/scripts/guard.py" snapshot --repo . --token "<short-slug>"
```

Skip only if the environment has no shell tool (for example, a read-only Plan mode).

### 2. Capture real app & surrounding-section context (read-only)

When `bash` is available, run `scripts/inspect_context.py` first to pull theme tokens, fonts, layout widths, chrome files, and the **parent files where the target component mounts** in one call:

```bash
python3 "<skill-dir>/scripts/inspect_context.py" scan --repo . --focus "<component-or-route>" --check-servers
```

Then read only the key files it surfaces (read-only):
- The target component (if improving an existing element) **and its parent page/section** (1–2 real sibling blocks above/below/beside it)
- The real surface palette (light/dark backgrounds, borders, typography, container `max-width`, grid/spacing rhythm)
- Real copy, labels, dates, or data from the repo (never Lorem Ipsum)
- **Live app visual capture (optional, high leverage):** If `dev_servers` reports a live local server and you have a browser/screenshot tool — or the user attached a screenshot — inspect the live section to match exact layout/visuals, and optionally encode a cropped section backdrop with `python3 "<skill-dir>/scripts/inspect_context.py" embed-image --file "<path>" --max-width 960` so options can composite directly in place.

### 3. Design 2–3 genuinely distinct in-situ options

Read [references/craft.md](references/craft.md) for in-situ staging patterns and directional craft hints.

- Preserve your own visual judgment and creativity: adapt controls, framing, scale, and motion previews to the specific UI element instead of forcing rigid boilerplate.
- Make options structurally or conceptually distinct (different layout, metaphor, or interaction), not color swaps of one design.
- When redesigning an existing component, keep its real slot and neighbors identical across options (and optionally include a `Current` baseline) so the user sees the true visual delta.

### 4. Present on the best surface for the current host

Choose **one** path and read only that reference. Always prefer the host's native in-chat visualization or generative UI surface when available — do **not** run `scripts/present.py` or open an external browser on native desktop/IDE hosts:

- **Native in-chat / generative UI surface available** — **Claude Code Desktop** (`mcp__visualize__show_widget` / `Artifact`; check deferred tools via `ToolSearch` if needed), **Codex Desktop** (`visualize` skill / `visualize`), **Antigravity** (`generative_ui` / `ArtifactMetadata` / `<agent-embed>`), or **Cursor IDE** (`visualize` skill / `<cursor-content>`, not `canvas`) → read [references/host-native.md](references/host-native.md) and hand off cleanly to that native surface.
- **Terminal / CLI agent or no native visual surface** (`mca`, Codex CLI, Gemini CLI, OpenCode, Claude Code CLI, SSH/headless, or read-only Plan mode) → read [references/host-fallback.md](references/host-fallback.md) and present via `scripts/present.py` (or structured in-chat wireframes if shell/browser access is unavailable).

### 5. Verify and ask for a decision

If you ran `snapshot`, verify zero drift before answering:

```bash
python3 "<skill-dir>/scripts/guard.py" verify --repo . --token "<short-slug>"
```

Then respond concisely with:
- A 1–2 line summary of each option and its key tradeoff
- Confirmation that **nothing in the repo has changed**
- A prompt to pick or iterate (for example: *"Pick an option — e.g. 'Build B' or 'B, but tighter padding' — before I edit code."*)

## Iterating & Exiting Mockup Mode

- **Stay in mockup mode** on directional tweaks (*"B, but with a stamp instead of tape"*, *"try two more mobile options"*): run another fast in-situ round on the same surface without touching the repo (on hosts with immutable visualization files like Cursor, always use a fresh slug).
- **Exit mockup mode** only when the user gives an explicit go-ahead to implement (*"build B"*, *"go with the postmark version"*, *"implement option 2"*). Then implement cleanly in the codebase.
- **Compaction note:** If a long session compacts while iterating, preserve the active option names and keep repo edits paused until the user explicitly picks one.
