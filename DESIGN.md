---
name: social-drafts-dashboard
mode: operate
colors:
  bg-canvas: { light: "#f5f5f6", dark: "#141414" }
  bg-sidebar: { light: "#efeff1", dark: "#141414" }
  bg-surface: { light: "#ffffff", dark: "#1a1a1a" }
  border-hairline: { light: "rgba(20,20,20,0.075)", dark: "rgba(255,255,255,0.065)" }
  text-primary: { light: "#1c1c1e", dark: "#f2f2f2" }
  text-muted: { light: "#5f5f64", dark: "#a3a3a7" }
  action-primary: { light: "#1a1a1a", dark: "#f0f0f0" }
  action-primary-ink: { light: "#ffffff", dark: "#141414" }
  accent: { light: "#0071e3", dark: "#2f8fff" }
  ok: { light: "#186f3b", dark: "#4cc38a" }
  warn: { light: "#9a4d00", dark: "#e8a13d" }
  danger: { light: "#bd261f", dark: "#ff6b63" }
typography:
  body: "InterVar, -apple-system, BlinkMacSystemFont, 'Segoe UI', system-ui, sans-serif"
  mono: "ui-monospace, SFMono-Regular, Menlo, monospace"
  weights: [400, 500, 600]
  scale: "titre 26/600, section 16/600, corps 14/400, meta 12/400-500"
spacing: [4, 8, 10, 12, 14, 16, 20, 24, 32]
radii: { control: "8px", card: "14px", chip: "6px" }
icons: "SVG inline style Lucide · trait 1.6 · 14/16 px · currentColor"
---

# Design System: social-drafts dashboard

## North Star
A quiet social desk: neutral surfaces, flat rows separated by hairlines, quiet status pills and project dots; only real states (to review, scheduled, failed) carry color.

## Chrome vs Moments
- **Chrome (95 %)**: light canvas `#f5f5f6` / surface `#ffffff`, dark `#141414` / `#1a1a1a`, borders 6.5–13 %, zero shadows on cards, primary action in blue `accent`.
- **Signature**: blue primary action, active nav/filter accents and selected chips, post visuals when present (real cover/video), project color dots, quiet status pills and metric numbers.

## Token Intent
- `action-primary`: the primary action of the view (Review when posts wait, Retry in an error) uses the blue `accent`, its ink and hover; alerts and post actions stay quiet.
- `accent`: primary buttons, links, focus ring, active nav icon, selected filter chips, Full text summary and custom dots; card and nav row surfaces stay neutral.
- `ok` / `warn` / `run` / `bad` / `idle`: real post or connection state only, as quiet tinted pill/dot/text.
- `mono`: never on labels; reserved for data paths.

## Controls & Components
- Buttons 36 px (44 touch), radius 8. Segmented filters neutral raised selected. Pickers (Projects and Accounts on Posts) are theme popovers, keyboard Enter/Space/Arrows/Escape, aria combobox/listbox, replacing both native selects.
- Post cards: surface + hairline border, 4:5 visual, status and format chips, acts in a row; no inner cards, no colored left stripe.
- States: skeleton tiles/posts, empty states per list, error banner with Retry, disabled refresh text, long text behind Full text or ellipsis + title, reduced motion.

## Non-negotiables
- Zero raw color or font outside token blocks; zero Unicode glyph/emoji icons; zero native select; no `A · B · C` chains or em-dashes.
- Nothing below 12 px; muted ≥ 4.5:1 both themes; touch targets 44 px.
