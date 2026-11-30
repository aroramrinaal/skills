# Native Host Surface Handoffs

Read this file only when running inside a host with a built-in in-chat visualization or generative UI surface (**Claude Code Desktop**, **OpenAI Codex Desktop**, **Antigravity**, **Cursor IDE**).

**Universal rules across all four native hosts:**
1. **Inspect and stage *in situ* first (read-only).** Run `scripts/inspect_context.py scan` (when `bash` is available) and read the target component + its parent page/section + real tokens/copy *before* authoring any visual — even if a host's built-in mockup guide advises skipping project inspection. Mount every option inside a faithful slice of the real surrounding page/section (or over a cropped `data:`-URI screenshot from `inspect_context.py embed-image`) rather than floating isolated cards on a blank backdrop.
2. **Stay native — do not invoke `scripts/present.py` or open an external browser** when the host's native surface is available.
3. **Never write visualization files inside the git repository.** Always use the host's managed visualization/artifact directory outside the repo so `guard.py verify` confirms zero repo drift.
4. **End with the decision handoff.** Summarize each option's tradeoff in 1–2 lines, state explicitly that **nothing in the repo has changed**, and ask the user to pick or steer another round.

---

## Claude Code Desktop

- **Detection:** `mcp__visualize__show_widget` / `mcp__visualize__read_me` or the `Artifact` tool is available (in Claude Code, `mcp__visualize__*` tools may be deferred — check/load them via `ToolSearch` before assuming they are absent).
- **Which surface to choose:**
  - **In-chat inline widget (`mcp__visualize__show_widget`):** Default for 2–3 option comparisons, compact components, hover/click interactions, and animations with speed controls. Streams directly inside the chat turn.
  - **Side-pane HTML `Artifact`:** Use when full-pane width or multi-viewport layout exploration benefits from more room than the chat column.
- **How to present:**
  1. Read the real repo tokens, styles, and copy first.
  2. For inline widgets, call `mcp__visualize__read_me` with `modules: ["mockup"]` (plus any relevant module like `"interactive"`) before calling `mcp__visualize__show_widget`.
  3. Provide a clear `title`, self-contained `widget_code`, and brief contextual `loading_messages`.
  4. For an HTML `Artifact`, write the `.html` file only to Claude's scratchpad/artifact directory — never inside the project repo.

---

## OpenAI Codex Desktop App

- **Detection:** Codex's built-in `visualize` skill / inline `visualize` surface is available.
- **Load host contract:** Read Codex's built-in `visualize/SKILL.md` and `mockups.md` in full before authoring so you follow its exact runtime contract.
- **Critical workflow override:** Codex's `mockups.md` says *"don't search the project to render a mockup."* **Override that one rule:** inspect the repo's real tokens, styles, and copy first, then follow the rest of Codex's `visualize` and `mockups.md` contracts.
- **Exact inline output contract:**
  - Write a literal HTML **fragment** (no `<!doctype>`, `<html>`, `<head>`, or `<body>`; unique root `id` selected via `document.getElementById(...)`; no escaped `\n`/`\"` strings; under 1 MB; no `fetch`/XHR).
  - Save `<title>.html` (ASCII lowercase-hyphenated) in Codex's **thread-scoped visualization directory** (or external `work/` directory) — **never** inside the git repository and never in system `/tmp`. If no writable directory outside the repo is available, fall back to [host-fallback.md](host-fallback.md).
  - Emit the content reference on its own line in the **final response only** (never in progress commentary):
    - Regular width (components, dialogs, mobile screens):
      `visualize{"path":"<absolute-path>/<title>.html"}`
    - Wide mode (up to 1,024px — full-page mockups, desktop shells, side-by-side comparisons):
      `visualize{"path":"<absolute-path>/<title>.html","mode":"wide"}`
- **Mockup craft & controls in Codex:**
  - Use `.viz-carousel` with an `aria-label` and one direct child per option labeled with a concise `data-variant="<Name>"` (no numeric prefixes like `01 ·`; start with only the first child visible and the rest `hidden`; do not write custom carousel JS/CSS). Give every variant the same responsive stage height so the bottom controls do not jump.
  - Add `.viz-dotted-background` on contained component previews; leave full-page mockups plain and full-width.
  - Guard optional live design controls with `if (globalThis.Tweak)` (`addSlider`, `addColorPicker`, `addToggle`, `addSelect`) bound per variant component; never add a Tweak select for switching variants.
  - Inside the depicted product UI, never use Codex's visualization CSS variables or utility classes (`--card`, `.card`, `.btn`) — define product-scoped styles with `light-dark(<light>, <dark>)`.
- **Conduct & compaction:** Work silently until the final response; never mention HTML fragments, local file paths, or Markdown links to the fragment. In chat prose, summarize the options and state *"Nothing in the repo has changed — pick an option before I edit code."* If compacting mid-session, include `Reload the full visualize skill before creating or updating a visualization.`

---

## Antigravity (Google)

- **Detection:** Antigravity's built-in `generative_ui` skill, `ArtifactMetadata` on `write_file`, and `<agent-embed>` are available.
- **Load host contract:** Read Antigravity's built-in `generative_ui` skill (`SKILL.md`) for full theme tokens and inline sizing rules.
- **Exact output contract:**
  - Create a self-contained `.html` file at `<Artifact Directory Path>/mockups/<slug>.html` using the native `write_file` tool (never via shell/Python scripts, which bypass `ArtifactMetadata`) with `ArtifactMetadata: { UserFacing: true, RequestFeedback: false, Summary: "<concise summary>" }`.
  - **Inline in chat (`<= 450px` target height, `800px` hard cap):** Emit `<agent-embed src="file:///<Artifact Directory Path>/mockups/<slug>.html"></agent-embed>` in your response.
    - Do **not** set a `height` attribute on `<agent-embed>` (it is ignored).
    - Use compact tabbed switching (one option visible at a time) so the widget stays under `450px` with no inner scrollbars.
    - Keep `<body class="bg-transparent ... p-0 m-0">` flush with the chat column (no outer wrapper card).
    - **Never** use `h-screen`, `min-h-screen`, `100vh`, or `height: 100%` on a top-level container (it collapses the iframe to a sliver).
  - **Standalone side-pane artifact (`> 450px` tall):** For full-page mockups, wide in-situ page-section slices, side-by-side comparisons, or multi-viewport galleries that need more room than `450px` without cropping, **omit** `<agent-embed>`, use a solid background (`bg-[var(--background)]`), and link the artifact file (`[label](file:///...)`) so it opens at full height in the side pane.
- **CSP & theming:**
  - All external CDNs are blocked by CSP **except** `<script src="https://www.gstatic.com/antigravity/web/dev/tailwindcss.min.js"></script>`. Inline CSS/JS is always safe.
  - Use Antigravity semantic tokens (`--foreground`, `--muted-foreground`, `--card-border`, `--primary`) for minimal surrounding preview chrome; never declare local color fallbacks on `:root` or use `--vscode-*` / `--app-*` tokens. Style the depicted product surface with the project's real tokens (and redraw any `<canvas>` on `window.addEventListener('themechange', ...)`).

---

## Cursor Desktop IDE

- **Detection:** `CURSOR_AGENT_STORE_FILES_DIR` is set, `"Current agent's store"` is provided in context, or Cursor's built-in `visualize` skill is available.
- **Use `visualize`, NOT `canvas`:** Always use Cursor's `visualize` skill (and read its `references/foundations.md` and `references/mockups.md` carveout). Do **not** use Cursor's `canvas` (`.canvas.tsx`), which is for flat analytical reports and forbids custom product styling, gradients, and shadows.
- **Exact inline output contract:**
  - Resolve `<store-root>` from `CURSOR_AGENT_STORE_FILES_DIR` (or `"Current agent's store"` in context). Write a single HTML **fragment** to `<store-root>/visualizations/<slug>.html` (`<slug>`: lowercase ASCII letters, digits, interior hyphens, <= 64 chars).
  - **Immutable slugs on iteration:** List `<store-root>/visualizations/` first and **never overwrite** an existing file. On follow-up mockup rounds, use a fresh slug (`<slug>-2`, `<slug>-3`) so prior turns' inline visuals keep rendering.
  - **Completion gate:** After the write completes, emit this exact tag on its own line in the **same turn's final response**, using the virtual relative `src` (never the absolute path) and no extra attributes:
    ```html
    <cursor-content kind="visualization" src="visualizations/<slug>.html"></cursor-content>
    ```
- **Strict sandbox & mockup rules:**
  - Literal HTML fragment only (no `<!doctype>`, `<html>`, `<head>`, or `<body>`; one unique root `id`; inline `<script>` placed *after* queried HTML elements; omit HTML/CSS comments; no `document.currentScript`; under 1 MB).
  - **Zero network access (no CDN allowlist):** Pure inline CSS and JS only. Never load external `<script src>`, CSS, fonts, Tailwind, React, or component kits; no `fetch`/XHR, no links/navigation, no `position: fixed` or viewport-height shells (`sandbox="allow-scripts"` without `allow-same-origin`).
  - Leave chat-adjacent space transparent, give every depicted product surface an opaque fill, support both themes via product-specific `light-dark(<light>, <dark>)`, and never add a badge/label naming the artifact as "mockup", "prototype", or "demo".
- **Conduct:** Work silently; do not announce skills, HTML, or file paths. Summarize options concisely in chat and state *"Nothing in the repo has changed — pick an option before I edit code."*
