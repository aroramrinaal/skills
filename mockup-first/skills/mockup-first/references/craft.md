# Visual Craft & In-Situ Staging Hints

These are directional hints to make design rounds fast, truthful, and high-signal — not rigid templates. Lean into your native design taste and tailor the stage to whatever UI element you are exploring.

## 1. Stage In Situ — Never Floating in a Void

The #1 failure mode of AI UI mockups is drawing an isolated component centered on a blank grey card. An isolated component hides proportion, visual weight, spacing rhythm, contrast against real neighbors, and how motion feels on the real page.

Match the **surrounding slice** to the scope of what you are designing:

| UI scope | How to stage it in situ |
|---|---|
| **Section component** (card, footer, banner, release tile, list row, CTA) | Render a faithful **page-section slice**: the real page surface background, real container `max-width` / grid columns, 1–2 real neighboring blocks immediately above and/or below (e.g., the preceding row or heading), and the candidate component mounted in its actual slot. |
| **Overlay or trigger-driven UI** (hover popover, tooltip, dropdown, modal, drawer) | Render the **real host line, button, or header bar** sitting on the real page surface so the user can actually hover/click and feel the entry/exit motion, z-layering, and placement over real content. |
| **Micro-component / badge / icon / README element** | Show **both** real `1×` scale inside its actual surrounding surface (e.g., real GitHub light/dark README card with the preceding row) **and** a `2×`–`3×` close-up zoom view so both page proportion and fine craft are visible. |
| **Full page, navbar, or multi-column layout** | Render the real app shell/chrome and realistic content rhythm at true desktop and phone widths (or provide a responsive width switcher). |
| **Complex / photographic live app screen available** | If you captured a live screenshot (or the user attached one), either faithfully mirror the surrounding section in HTML/CSS or composite interactive candidate options directly over a cropped `data:`-URI backdrop from `scripts/inspect_context.py embed-image`. |

When improving an **existing** component, keep the surrounding page slice identical across options (and optionally include a `Current` baseline) so the user compares the real delta immediately.

## 2. Distinct Directions, Not Recolors

- Offer **2–3 options** that differ in **structure, hierarchy, visual metaphor, or interaction model** — not the same layout with three accent colors.
- Give each option a short, memorable name so the user can refer to it naturally (e.g., `Date-Due Slip`, `Postmarked Corner`, `Split-Flap Board`).
  - Use lettered labels (`A · ...`, `B · ...`, `C · ...`) in galleries and chat summaries.
  - Inside Codex's `.viz-carousel`, omit ordinal prefixes on `data-variant` (Codex's carousel displays the index automatically).

## 3. Honest Proportions, Real Copy, Real Surfaces

- Pull **real strings, numbers, dates, and component structure** from the repository. Real text length exposes wrapping, truncation, and hierarchy problems immediately; Lorem Ipsum hides them.
- Match the **real surrounding surfaces** where the element lives (for example, the app's exact `#000000` / `#0a0a0a` canvas, GitHub light `#ffffff` + dark `#0d1117` README surfaces, or the exact CSS variables reported by `inspect_context.py`).
- Respect existing typography, border radii, spacing rhythm, and accent tokens unless the user explicitly asks to break away from them.

## 4. Make Sizing, Motion & Interaction Inspectable

Add only the inspection cues that genuinely help evaluate **this** design — omit controls that add noise:

| What you are mocking up | Helpful inspection cues to consider |
|---|---|
| **Responsive page, navbar, grid, or adaptive card** | Breakpoint width switcher (e.g., phone `375px`, tablet `768px`, desktop `1440px`) or paired desktop + phone frames so wrapping and proportions are obvious. |
| **Small component, badge, icon, or micro-detail** | Real `1×` in-situ view alongside a `2×` or `3×` close-up toggle. |
| **Theme-sensitive UI (light/dark site or GitHub README)** | Light / Dark surface toggle (or paired light + dark real-surface frames when compact enough to scan side by side). |
| **Animation, hover transition, or physics micro-interaction** | Live motion in context with speed controls (`1×`, `0.5×`, `0.2×`, `Pause`, `Replay`) so the user can inspect timing, easing, arcs, and settle states. Honor `prefers-reduced-motion`. |
| **Interactive widget, popover, drawer, or form flow** | Real working states (hover, click, toggle, empty/loading/populated) rather than frozen static pictures. |

## 5. Keep Mockup Chrome Quiet

- Let the in-situ app slice and candidate UI own visual attention. Keep preview toolbars minimal.
- Keep prose explanations in your chat reply, not as paragraphs inside the mockup.
- Make the first paint immediately useful without requiring clicks or setup.
