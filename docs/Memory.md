# AEGIS Curated Memory

Non-obvious, durable facts and gotchas. Standing rules live in `Rules.md`
(this file links instead of restating them); phase status lives in
`Phases.md`; record shapes live in `Schema.md`.

- AEGIS is a local Windows Python/PySide6 desktop application. The UI calls
  Python services directly; there is no public HTTP backend.
- `DecisionEngine` output is a shared contract consumed by terminal state and
  GUI code. The required key list and validation behavior are documented in
  `API-Contracts.md`; never substitute defaults for missing required fields.
- Paper context uses `PAPER_MANUAL` and `PAPER_SYSTEM` sources (rationale in
  `Decisions.md`). Preserve source identity when adding research or reporting.
- Backtest PnL is net of fees, while R is based on gross price-risk movement.
  Small targets can reach take-profit and still lose after fees.
- Trade PnL is monetary: `quantity x price difference - fees`, never the raw
  price difference. Leverage changes margin, not PnL for a fixed quantity.
  `pnl_per_unit` preserves the price difference (see `Schema.md`).
- Learning data lives in `data/learning/` as one JSON file per closed trade;
  ingestion is deduplicated and safe to re-run at any time.
- The candlestick chart uses its own palette (`#00d26a`/`#ff5c5c` on
  `#0f1116`) that diverges from the theme tokens — see "Chart conventions" in
  `Design.md` before touching chart or orderbook colors.
- `decision_context.jsonl` embeds candles and orderbook snapshots per trade
  and grows unboundedly; there is no pruning today (see `Schema.md`).
- Logs go to `data/logs/aegis.log` with rotation; log files are local only
  (see `Environment.md`).
- Validation claims require adequate sample size and out-of-sample evidence —
  a high win rate from a small sample is not validation (targets and gates in
  `Phases.md` and `PRD.md`).
- Before changing persisted fields or database queries, follow the schema rule
  in `Rules.md`: check `Schema.md` first, and update it in the same change.
