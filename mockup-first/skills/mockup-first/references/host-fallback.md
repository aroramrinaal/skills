# Fallback Presentation (CLI, Terminal Agents, Headless & Plan Mode)

Read this file when the host has **no** built-in visual rendering surface (for example: `mca`, Codex CLI, Gemini CLI, OpenCode, Claude Code CLI, SSH/cloud sessions, or read-only Plan mode). Hosts *with* a native surface (Tier A) are covered in [host-native.md](host-native.md).

## Contents

- [Pick a tier](#pick-a-tier)
- [Tier B — Terminal agent with `bash`](#tier-b--terminal-agent-with-bash)
  - [Approach 1: Freeform self-contained HTML](#approach-1-freeform-self-contained-html)
  - [Approach 2: In-situ gallery via `assets/gallery-shell.html`](#approach-2-in-situ-gallery-via-assetsgallery-shellhtml)
  - [Gallery spec reference](#gallery-spec-reference)
  - [What `present.py` does](#what-presentpy-does)
  - [Reading the result and handling errors](#reading-the-result-and-handling-errors)
  - [Iteration rounds](#iteration-rounds)
- [Tier C — No `bash`, read-only Plan mode, or headless](#tier-c--no-bash-read-only-plan-mode-or-headless)

## Pick a tier

| Situation | Tier |
|---|---|
| `bash` available (browser may or may not be reachable) | **B** — publish a self-contained HTML file with `scripts/present.py` |
| No `bash`, read-only Plan mode, or no way to write outside the repo | **C** — wireframes in chat |

## Tier B — Terminal agent with `bash`

Never write mockup files into the git repository, and **never** start a background HTTP server (`python3 -m http.server &`) — background servers hang agent shell timeouts or leak ports. Instead, produce a **100% self-contained single HTML file** (zero external CDNs, inline CSS and JS, works cleanly over `file://`) and publish it through `scripts/present.py`.

Choose whichever authoring approach best fits the UI element you are mocking up.

### Approach 1: Freeform self-contained HTML

Maximum creative freedom. Write any complete `<!doctype html>` page tailored to the UI element (custom stage, bespoke light/dark surfaces, zoom loupe, motion scrubber, interactive states) and pipe it to `present.py`:

```bash
python3 "<skill-dir>/scripts/present.py" \
  --repo . \
  --slug "<short-slug>" \
  --stdin <<'EOF'
<!doctype html>
...
EOF
```

Use `--from-file <path>` instead of `--stdin` when the HTML already exists in a file **outside** the repo.

### Approach 2: In-situ gallery via `assets/gallery-shell.html`

An instant zero-boilerplate gallery: each option renders in its own iframe (so real `@media` queries respond to width changes and CSS never leaks between options), with an **In Page / Isolated** toggle, animation speed + replay controls, and a 1-click **"Copy my pick"** bar. Pass a JSON spec with `--spec-stdin` (or `--spec-file <path>`).

Provide `context` once so every option mounts **in place** between your real surrounding page sections on the app's exact light/dark surface and `maxWidth`. Enable **only** the controls relevant to this UI element — omit unused controls so the preview stays clean:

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

### Gallery spec reference

Root fields:
- `title` / `subtitle` (strings): Gallery heading. `--title` on the command line overrides `title`.
- `head` (string): Shared `<style>` (e.g., the real CSS variables from `inspect_context.py`) injected into every option iframe.
- `options` (**required**, non-empty array): One object per option:
  - `html` (string): The option's markup, including its own `<style>`.
  - `id` (string): Short label. Defaults to `A`, `B`, `C`… by position.
  - `name` (string): Display name. Defaults to `Option <id>`.
  - `summary` (string): One-line description shown with the option.
  - `baseline` (`true`/`false`): Marks a `Current` baseline tab (dashed badge, excluded from pick buttons so the user picks among new candidates while comparing against what ships today).

`context` (optional object) stages every option **in situ** inside a shared surrounding page slice:
- `beforeHtml` / `afterHtml`: Real surrounding section markup mounted directly above and below each option. Automatically enables the **`In Page` / `Isolated`** toggle (`C` shortcut; defaults to `In Page`).
- `surfaceLight` / `surfaceDark`: Exact light/dark page canvas colors from the real app (e.g., `#fafafa`, `#0d1117`).
- `maxWidth` / `padding`: Real page container width (e.g., `"760px"`) and stage padding (`"0"` for full-bleed page slices).

`controls` (optional object) — include only what the element needs:
- `theme` (`true`/`false`): Light / Dark toggle; sets `data-theme="light"|"dark"` and a `.dark` class inside every option iframe.
- `widths` (array of px numbers, `[]` to hide): Responsive width presets that resize the iframe so real `@media` queries trigger. `defaultWidth` picks the starting width (`"auto"` fills the window).
- `zoom` (array of scales, `[]` to hide): Zoom buttons — useful for badges, icons, and footers.
- `speed` (`true`/`false`): `1× / 0.5× / 0.2× / Pause` + **`Replay`**, driving `--mockup-speed`, Web Animations `playbackRate`, and a `mockup:replay` event inside each iframe.
- `sideBySide` (`true`/`false`): Side-by-Side comparison view alongside the single-option tabs.

### What `present.py` does

- Writes atomically outside the repo to `${XDG_CACHE_HOME:-~/.cache}/mockup-first/<repo-slug>/<timestamp>-<slug>.html` (falls back to `$TMPDIR/mockup-first/...` if `~/.cache` is blocked by a sandbox). `--cache-dir <path>` overrides the base directory but is refused if it points inside the repo.
- Opens the file in the default browser in a detached process (`open` on macOS, `xdg-open` on Linux) unless `--no-open`, `$SSH_CONNECTION`, or `$CI` is set.
- Prints one JSON object to stdout, plus an OSC 8 clickable terminal link.

### Reading the result and handling errors

- **Success** (`"ok": true`, exit 0): JSON includes `path`, `file_url`, `opened`, and `open_reason`. Always put the exact `file://` URL in your reply so the user can reopen it — this matters most when `opened` is `false` (SSH, CI, `--no-open`), where the user must open it themselves or copy the file to their machine.
- **`warnings`** present: The HTML references an external `<script src>` or `<link href>`. Inline those assets and re-run; external CDNs often fail over `file://` or offline.
- **Failure** (`"ok": false`, exit 2): Read `error` and fix the cause — invalid JSON or an empty `options` list in the spec, empty HTML, no writable cache directory, or a `--cache-dir` inside the repo. Do not work around a refusal by writing into the repo; drop to Tier C if no external location is writable.

### Iteration rounds

- Each run writes a new timestamped file, so earlier rounds stay available; mention which file holds which round.
- Keep the same `context`, `head`, and `Current` baseline between rounds so only the options change.
- Use a slug that names the round (e.g., `footer-r2`) to keep the cache folder readable.

## Tier C — No `bash`, read-only Plan mode, or headless

When neither a native visual surface nor `bash` is available (for example, `mca` in **Plan mode**):

1. Do **not** abort awkwardly or edit repository files.
2. Sketch **2–3 clean, proportional ASCII/Unicode layout wireframes** directly in chat, each drawn inside its real neighbors (the row above/below, the container edge) and using real copy from the repo.
3. Follow with a compact comparison table (layout, visual feel, motion, tradeoffs).
4. If the user is in a read-only mode (such as `mca` Plan mode), add a 1-line note: *"Switch to Build mode if you want me to open an interactive HTML mockup in your browser — `guard.py` will still keep the repo untouched."*
