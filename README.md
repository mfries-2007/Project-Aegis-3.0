# AEGIS

Professional desktop crypto trading assistant for market analysis, trade
recommendations, risk management, trade lifecycle monitoring, and portfolio
monitoring.

AEGIS does not place orders automatically. Any live trade is placed manually by
the user after reviewing the recommendation and risk information.

## Project status

| Phase | Name | Status |
| --- | --- | --- |
| 0–4 | Foundation, exchange, market/indicator engine, decision engine, desktop terminal | Complete |
| 5 | Paper trading engine (virtual account, lifecycle, replay, exports) | Complete |
| 6 | Research and strategy-validation tooling (backtests, walk-forward matrix) | Complete (tooling) |
| 7 | Terminal stabilization and manual decision support | Complete |
| 8 | Paper trading validation dataset (`ANALYSIS`/`PAPER` modes) | Complete (exit criteria report NOT MET until sample accumulates) |
| 9 | AI learning database and strategy evidence | Substantial progress (evidence engine delivered; awaiting samples) |
| 10 | Statistical strategy validation | In progress (Wilson + min-sample + OOS gates delivered) |
| 11 | Live decision support | Not started |
| 12 | Optional sandbox automation (explicit approval required) | Not started |
| 13 | Controlled pilot or manual-only completion | Not started |

`docs/Phases.md` is the **canonical phase definition and status source**; this
table only summarizes it.

## What the terminal provides today

- BTCUSD and ETHUSD market data, indicators, charts, order book, positions,
  and portfolio panels, symbol-aware end to end.
- Explainable recommendations (trend following, pullback, breakout, range,
  liquidity sweep, FVG) with risk, entry, stop-loss, targets, confidence,
  regime, and execution-readiness — clearly separated from market bias.
- A separate `ANALYSIS`/`PAPER` execution-mode selector. `ANALYSIS` is the
  safe default; `PAPER` enables virtual-account updates while live exchange
  data drives prices. Paper entries must use the DecisionEngine candidate
  contract with `execution_ready=True`, exposed through `PAPER ENTRY`,
  `CLOSE PAPER`, `PARTIAL 50%`, and `BREAK EVEN` actions. Open positions and
  balance recover from JSONL state after restart.
- Optional **paper automation** (`AUTO` toggle, off by default):
  deterministic auto-entry of `PAPER_SYSTEM` positions on execution-ready
  decisions and automatic break-even / trailing / partial management,
  with a consecutive-loss pause. Paper account only — AEGIS still never
  places live orders.
- A **phase analytics panel** in the terminal: registry-driven Phase 8
  validation and Phase 9 evidence reports (with slots reserved for later
  phases) and a refresh button.
- Exchange economics (`config/instruments.py`) verified against the
  exchange API: per-symbol lot size, tick size, and maker/taker fees feed
  position sizing, paper PnL, backtests, and automation from one source.
- Paper-trade context records distinguished as `PAPER_MANUAL` (terminal) or
  `PAPER_SYSTEM` (automated candidate path), retained separately for research
  and compared separately before any validation.
- Read-only strategy research grouped by strategy and market regime, plus an
  independent walk-forward research matrix with conservative stop-loss-first
  outcomes, fees, R multiple, MFE/MAE, and per-strategy expectancy.
- An optional funding-goal display (`FUNDING GOAL` toolbar control) reporting
  paper/live portfolio PnL against a locally saved target
  (`data/funding_goal.json`). It never affects risk, sizing, or decisions.
- `EXPORT XLSX` toolbar action writing every closed trade (signal-tracked and
  paper) to an Excel workbook with a summed PnL total row and a summary sheet.
- Trade PnL is monetary and net of fees: quantity x price difference. Stored
  records keep `quantity`, `leverage`, `fees`, and `pnl_per_unit`; leverage
  changes margin, not PnL for a fixed quantity.
- A file-based learning database (`data/learning/`): one deduplicated JSON
  record per closed trade (joined with regime/session context), deterministic
  features, realized-outcome labels, a research-only Naive Bayes model with
  threshold buckets, and a per strategy|regime evidence table with validation
  gates (`python -m learning evidence`). Ingestion runs at startup or via
  `python -m learning`; models never alter live decisions (see
  `docs/Decisions.md`).
- `python -m paper_trading.validation` renders the Phase 8 exit-criteria
  report: per-source metrics, risk gates (consecutive losses, worst-day PnL),
  and the checklist that Phase 9/10 evidence can rely on.

## Validation rules

- The current validation target is 75% profitable closed trades with a
  minimum sample, positive expectancy, realistic fees/slippage, and
  out-of-sample confirmation. Reaching the target is never assumed or
  guaranteed; a 65% figure is a reporting milestone, not a promise.
- Paper-trade contexts persist to `data/paper_trading/decision_context.jsonl`
  (candidate, market snapshot, candles, indicators, orderbook, risk, regime,
  outcome) and form the first training/validation dataset. Future manually
  placed live trades may be stored alongside them with their source clearly
  identified.
- Run backtests manually after a meaningful paper sample has accumulated and
  after any major strategy or risk-rule change. Do not tune strategy to force
  a win rate; require minimum sample, realistic costs, and out-of-sample
  results. See `docs/PRD.md` for success criteria and explicit non-goals.

## Running and building the app

- Dev run: `python main.py` (console app; logs + notifications also land in
  `data/logs/` and `data/notifications.log`).
- Desktop notifications: paper trade open/close, auto-entries and pauses,
  and HIGH CONVICTION verdicts surface as native OS toasts (tray) and are
  always appended to `data/notifications.log`.
- Windows .exe build: `pip install pyinstaller` once, then
  `python tools/build_exe.py` -> `dist/AEGIS/AEGIS.exe`. Keep the whole
  `dist/AEGIS` folder together; copy your `.env` next to the exe; data,
  logs, and the candle archive are created beside it (see `core/paths.py`,
  overridable with `AEGIS_BASE_DIR`).
- Candle coverage check: `python -m tools.candle_report` shows candles per
  day per symbol and progress toward the 30,000-candle backtest threshold.

## Roadmap

1. Phase 9 (continuing): persist full market context, indicators, order book,
   decisions, lifecycle events, and trade-quality data for every paper trade.
2. Phase 10: validate setups by symbol, timeframe, regime, and session with
   minimum samples, fees, slippage, drawdown, and out-of-sample replay.
3. Phase 11: expose only statistically validated manual-trading
   recommendations with risk limits and an audit trail.
4. Live order automation remains out of scope unless separately approved
   (Phase 12).

## Documentation index

| Document | Contents | Update when… |
| --- | --- | --- |
| `docs/PRD.md` | Product requirements, users, success criteria, non-goals | scope, users, or success criteria change |
| `docs/Architecture.md` | Stack, repository structure, data flow | modules, dependencies, or entry points change |
| `docs/API-Contracts.md` | Service boundaries and the decision contract | a service request/response contract changes |
| `docs/Schema.md` | All persisted record shapes and store ownership | any persisted field, file, or table changes (**always check before DB changes**) |
| `docs/Phases.md` | Canonical phase definitions and status | phase status changes |
| `docs/PROJECT_ROADMAP.md` | Current implementation, evidence status, and prioritized roadmap | priorities, readiness evidence, or blockers change |
| `docs/Progress.md` | Phase-keyed changelog of delivered work | a phase or milestone is delivered |
| `docs/Decisions.md` | Decision log (context/decision/alternatives/why) | a significant engineering decision is made |
| `docs/Bugs.md` | Bug register with regression-test links | a bug is found or fixed |
| `docs/FRONTEND_HEALTH_ISSUES.md` | Desktop app and `.exe` defect register: responsiveness, stability, build | a frontend defect is found or fixed |
| `docs/BACKTEST_PROCESS_AND_VECTORIZATION_PLAN.md` | Backtest round procedure, result layout, loss analysis, speed plan | the round pipeline or speed work changes |
| `docs/Testing.md` | Suite facts, gaps, definition of done | tooling or test policy changes |
| `docs/Design.md` | UI design system (colors, type, spacing) | theme tokens or component conventions change |
| `docs/Environment.md` | Environment variables, setup, logging, troubleshooting | setup or configuration changes |
| `docs/Rules.md` | Engineering rules (patterns, errors, security, schema rule) | a standing engineering rule changes |
| `docs/Memory.md` | Curated cross-cutting facts and gotchas | a non-obvious, durable fact is learned |
| `README.md` | This overview and doc index | project state changes materially |
