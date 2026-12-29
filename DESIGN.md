---
name: social-drafts-dashboard
mode: operate
design_system: "Harness Design System v2.1 — Monochrome Precision"
colors:
  bg-rail: { light: "#f5f5f5", dark: "#050505" }
  bg-canvas: { light: "#fcfcfc", dark: "#09090b" }
  bg-surface: { light: "#f1f1f2", dark: "#121215" }
  bg-control: { light: "rgba(9,9,11,0.06)", dark: "#1b1b1f" }
  border-hairline: { light: "rgba(9,9,11,0.08)", dark: "rgba(255,255,255,0.08)" }
  border-strong: { light: "rgba(9,9,11,0.15)", dark: "rgba(255,255,255,0.15)" }
  text-primary: { light: "#09090b", dark: "#fafafa" }
  text-muted: { light: "#52525b", dark: "#a1a1aa" }
  text-dim: { light: "#63636e", dark: "#82828c" }
  action-primary: { light: "#09090b", dark: "#fafafa" }
  action-primary-ink: { light: "#fafafa", dark: "#09090b" }
  focus: { light: "rgba(9,9,11,0.35)", dark: "rgba(250,250,250,0.35)" }
  ok: { light: "#166534", dark: "#22c55e" }
  warn: { light: "#92400e", dark: "#f59e0b" }
  danger: { light: "#b91c1c", dark: "#f87171" }
typography:
  body: '"Geist", -apple-system, BlinkMacSystemFont, "Segoe UI", system-ui, sans-serif'
  mono: '"Geist Mono", ui-monospace, "SF Mono", SFMono-Regular, Menlo, Consolas, monospace'
  weights: [400, 500, 600]
  scale: "title 26/600, section 16/600, body 14/400, meta 12/400-500"
spacing: [4, 8, 10, 12, 14, 16, 20, 24, 32]
radii: { control: "8px", surface: "12px", chip: "6px" }
icons: "inline Lucide-style SVG, 1.6px stroke, 14/16px, currentColor"
---

# Design System: social-drafts dashboard

## North Star
A quiet monochrome social desk (Harness Design System v2.1 — Monochrome Precision): deep rail and open
canvas, hairline-separated lists and tables, visual post cards on `--bg-surface`, zero decorative blue;
only real states (to review, failed, ok) and post visuals carry color.

## Chrome vs Moments
- **Chrome (95 %)**: light rail `#f5f5f5`, canvas `#fcfcfc`, surface `#f1f1f2`; dark rail `#050505`,
  canvas `#09090b`, surface `#121215`, control `#1b1b1f`; hairline borders at 8% / 15% opacity; monochrome
  primary actions (`#fafafa` / `#09090b` inverted per theme).
- **Open Canvas**: flat alert lists, mini-row lists, accounts tables, and fact sheets sit directly on the
  canvas separated by hairlines. `--bg-surface` is reserved for KPI tiles (`.tile`), visual post cards
  (`.post`), popovers (`.pick-menu`), and empty states.
- **Signature**: real post visuals (4:5 cover/video), project color dots, semantic status pills, and
  `Geist Mono` tabular metrics and timestamps.

## Token Intent
- `action-primary` / `acc`: monochrome primary action (Review when posts wait, Retry in an error), active
  nav icon, selected filter chips, Full text summary, and focus ring; zero decorative blue.
- `ok` / `warn` / `bad` / `idle`: real post or connection state only, as quiet tinted pill/dot/text.
- `Geist Mono` (`tabular-nums`): counts, KPI tile numbers, scheduled dates/times, badges.

## Controls & Components
- Buttons 36 px (44 touch), radius 8. Segmented filters neutral raised selected. Pickers (Projects and
  Accounts on Posts) are theme popovers, keyboard Enter/Space/Arrows/Escape, aria combobox/listbox,
  replacing both native selects.
- Post cards: surface + hairline border, 4:5 visual, status and format chips, acts in a row; no inner
  cards, no colored left stripe.
- States: skeleton tiles/posts, empty states per list, error banner with Retry, disabled refresh text,
  long text behind Full text or ellipsis + title, reduced motion.

## Non-negotiables
- Zero raw color or font outside token blocks; zero decorative blue; zero Unicode glyph/emoji icons; zero
  native select; no `A · B · C` chains or em-dashes.
- Nothing below 12 px; muted >= 4.5:1 both themes; touch targets 44 px.
