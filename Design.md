# AEGIS UI Design System

## Color palette

- `bg`: `#1E1F22`
- `bg-muted`: `#25262A`
- `surface`: `#2B2D30`
- `border`: `#3B3D40`
- `text`: `#FFFFFF`
- `text-muted`: `#B8BBC2`
- `primary`: `#2D7DF4`
- `success`: `#35D07F`
- `danger`: `#E05260`
- `warning`: `#F2B84B`

## Typography

Primary family: `Segoe UI`, matching the current Qt theme.

- `h1`: 18pt, bold
- `h2`: 16pt, bold
- `h3`: 14pt, semibold
- `h4`: 12pt, semibold
- `h5`: 11pt, semibold
- `h6`: 10pt, semibold
- body: 10pt, regular
- caption: 9pt, regular, `text-muted`

## Spacing and radius

Spacing scale: `4px`, `8px`, `12px`, `16px`, `24px`, `32px`.
Use `8px` for compact controls, `12px` for list items, `16px` for panel
padding, and `24px` for page-level separation.

Radius conventions: `8px` controls/badges, `14px` cards, `0px` where a
container must remain edge-to-edge.

## Reference components

- **Button:** primary uses `primary` with white text; hover lightens the
  background; pressed darkens it; disabled uses `border` and `text-muted`.
- **Card:** `surface` background, `border` outline, `14px` radius, `16px`
  internal padding.
- **Status badge:** compact `8px` radius; success/danger/warning colors convey
  state and must not be the only indication of meaning.

## Chart conventions

The candlestick chart (`app/widgets/market/`) currently uses its own palette,
which **diverges from the semantic tokens above** — known inconsistency to
resolve in favor of tokens:

- Chart background: `#0f1116` (vs theme `bg` `#1E1F22`)
- Bullish/up candle and bid-side accents: `#00d26a` (vs `success` `#35D07F`)
- Bearish/down candle and ask-side accents: `#ff5c5c` / `#ff5555` (vs
  `danger` `#E05260`)

Until unified, new chart code should reuse the existing chart palette values
above rather than introducing a third set. When the tokens are adopted, update
this section and the widgets in the same change.

Rules that hold regardless of palette:

- Bullish/bearish must never be conveyed by color alone — pair with arrow
  glyphs, signed values, or text labels.
- Price-up/price-down coloring follows candle direction: close >= open is
  bullish, otherwise bearish.

## UI states

Every data panel defines four states, not just the loaded one:

- **Empty** — no data yet (e.g., no open positions): muted explanatory text on
  `bg-muted`, never a blank panel.
- **Loading** — during refreshes: keep previous values visible; indicate
  freshness rather than flashing empty.
- **Error** — service/exchange failure: user-visible message with the affected
  panel scoped to it; other panels keep working. Log context per `Rules.md`.
- **Stale/unavailable** — live data interrupted: mark data as not live; never
  present stale values as current.

## Contrast and accessibility

- Body text on `bg` must meet WCAG AA (4.5:1); `text-muted` `#B8BBC2` on
  `#1E1F22` satisfies it for captions but is not for long body copy.
- Do not rely on red/green alone (see chart conventions); status badges pair
  color with text by rule.
- Minimum interactive hit target: 24px height for compact toolbar controls.

## Dark mode

Dark mode is the current and only defined theme. New UI must use these semantic
tokens and the existing `app/themes/dark.qss`; no ad-hoc colors or fonts.
