# Fallback Presentation (CLI, Terminal Agents, Headless & Plan Mode)

Read this file when the host has **no** built-in visual rendering surface (for example: `mca`, Codex CLI, Gemini CLI, OpenCode, Claude Code CLI, SSH/cloud sessions, or read-only Plan mode).

## Tier B — Terminal Agent With `bash` (Local Browser Available)

Never write mockup files into the git repository, and **never** start a background HTTP server (`python3 -m http.server &`) — background servers hang agent shell timeouts or leak ports. Instead, produce a **100% self-contained single HTML file** (zero external CDNs, inline CSS and JS, works cleanly over `file://`) and publish it through `scripts/present.py`.

Choose whichever authoring approach best fits the UI element you are mocking up:

### Option 1: Freeform Self-Contained HTML (maximum creative freedom)

Write any complete `<!doctype html>` page tailored to the UI element (custom stage, bespoke light/dark surfaces, zoom loupe, motion scrubber, interactive states) and pipe it directly to `present.py`:

```bash
python3 "<skill-dir>/scripts/present.py" \
  --repo . \
  --slug "<short-slug>" \
  --title "<Mockup Title>" \
  --stdin <<'EOF'
<!doctype html>
...
EOF
```

### Option 2: Quick Modular In-Situ Gallery via `assets/gallery-shell.html`

When you want an instant zero-boilerplate gallery with isolated option iframes (so real `@media` queries respond to viewport width changes and CSS never leaks between options), an **In Page / Isolated** frame toggle, animation speed + replay controls, and a 1-click **"Copy my pick"** bar, pass a JSON spec to `present.py --spec-stdin`.

Provide `context` once so every option mounts **in place** between your real surrounding page sections (`beforeHtml` / `afterHtml`) on the app's exact light/dark surface and `maxWidth`. Enable **only** the controls relevant to this UI element — omit unused controls so the preview stays clean:

```bash
python3 "<skill-dir>/scripts/present.py" \
  --repo . \
  --slug "<short-slug>" \
  --spec-stdin <<'EOF'
{
  "title": "Profile README Last-Updated Footer",
  "subtitle": "Staged in situ below the real 'more projects' row on GitHub light & dark surfaces",
  "context": {
    "surfaceLight": "#ffffff",
    "surfaceDark": "#0d1117",
    "maxWidth": "760px",
    "padding": "24px",
    "beforeHtml": "<div class=\"prev-row\">...real preceding section from repo...</div>",
    "afterHtml": ""
  },
  "controls": {
    "theme": true,
    "widths": [375, 768, 1280],
    "defaultWidth": "auto",
    "zoom": [1, 2, 3],
    "speed": true,
    "sideBySide": true
  },
  "options": [
    {
      "id": "Current",
      "name": "Existing Footer",
      "baseline": true,
      "summary": "Current implementation in the repo for direct comparison.",
      "html": "<style>...</style><div class=\"current-footer\">...</div>"
    },
    {
      "id": "A",
      "name": "Date-Due Slip",
      "summary": "Cream library slip taped at top with stamped date and two faded history lines.",
      "html": "<style>...</style><div class=\"stage\">...</div>"
    },
    {
      "id": "B",
      "name": "Postmarked Corner",
      "summary": "Compact envelope corner cancelled with a circular postmark.",
      "html": "<style>...</style><div class=\"stage\">...</div>"
    }
  ]
}
EOF
```

#### Spec & control hints for `--spec-stdin`
- `context` (optional object): Stages every option **in situ** inside a shared surrounding page slice:
  - `beforeHtml` / `afterHtml`: Real surrounding section markup mounted directly above and below each candidate option. Automatically enables an **`In Page` / `Isolated`** toolbar toggle (`C` shortcut; defaults to `In Page`).
  - `surfaceLight` / `surfaceDark`: Exact light/dark page canvas colors from the real app (e.g., `#000000`, `#fafafa`, `#0d1117`).
  - `maxWidth` / `padding`: Real page container width (e.g., `"760px"`, `"1120px"`) and stage padding (`"0"` for full-bleed page slices).
- `options[].baseline` (`true`/`false`): Marks an optional `Current` baseline tab (dashed badge, excluded from pick buttons so the user picks among new candidates while comparing directly against what ships today).
- `controls.theme` (`true`/`false`): Adds Light / Dark toggle and sets `data-theme="light"|"dark"` + `.dark` class inside every option iframe.
- `controls.widths` (array of px numbers, e.g. `[375, 768, 1440]` or `[]` to hide): Adds responsive width presets that resize the option iframe so real CSS `@media` queries trigger.
- `controls.zoom` (array of scales, e.g. `[1, 2, 3]` or `[]` to hide): Adds zoom scale buttons — great for small badges, icons, and footers.
- `controls.speed` (`true`/`false`): Adds `1× / 0.5× / 0.2× / Pause` + **`Replay`** controls driving `--mockup-speed`, Web Animations `playbackRate`, and a `mockup:replay` event inside each iframe.
- `controls.sideBySide` (`true`/`false`): Adds a Side-by-Side comparison view alongside single-option tabs.
- `head` (optional string on root spec): Shared `<style>` (e.g., the real CSS variables from `inspect_context.py`) injected into every option iframe.

### What `present.py` does
- Writes atomically outside the repo to `${XDG_CACHE_HOME:-~/.cache}/mockup-first/<repo-slug>/<timestamp>-<slug>.html` (falls back to `$TMPDIR/mockup-first/...` if `$HOME/.cache` is blocked by a sandbox).
- Opens the file in the default browser in a detached process (`open` on macOS, `xdg-open` on Linux) unless `--no-open`, `$SSH_CONNECTION`, or `$CI` is set.
- Prints JSON with `path`, `file_url`, and `opened`, plus an OSC 8 clickable terminal link. Always include the exact `file://` path in your chat reply so the user can reopen it anytime.

## Tier C — No `bash`, Read-Only Plan Mode, or Headless Remote Session

When neither a native visual surface nor `bash` is available (for example, `mca` in **Plan mode**):

1. Do **not** abort awkwardly or edit repository files.
2. Sketch **2–3 clean, proportional ASCII/Unicode layout wireframes** directly in chat using real copy from the repo, followed by a compact comparison table (layout, visual feel, tradeoffs).
3. If the user is in a read-only mode (such as `mca` Plan mode), add a 1-line note: *"Switch to Build mode if you want me to open an interactive HTML mockup in your browser — `guard.py` will still keep the repo untouched."*
