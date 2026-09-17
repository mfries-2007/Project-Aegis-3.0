# AEGIS Delivery Phases

This file is the **single source of truth for phase definitions and status**.
`README.md` summarizes the current state; `Progress.md` records what changed.
If a phase number or status is mentioned anywhere else, it must match this
file.

## Completed phases

### Phase 0 — Foundation

**Goal:** establish the Python desktop application and local configuration.
**Includes:** `main.py`, `app/`, `core/`, `config/`, environment setup.
**Exit:** application launches and baseline tests pass.
**Status:** complete.

### Phase 1 — Exchange integration

**Goal:** connect Delta REST/WebSocket services safely.
**Includes:** `exchange/`, authentication, wallet, products, positions.
**Exit:** authenticated and public data paths work without leaking secrets.
**Status:** complete.

### Phase 2 — Market data engine

**Goal:** provide normalized candles and technical analysis.
**Includes:** `market_data/`, `indicators/` (RSI, EMA, SMA, MACD, ATR, ADX,
VWAP, momentum, Bollinger Bands).
**Exit:** BTCUSD/ETHUSD candle and indicator tests pass.
**Status:** complete.

### Phase 3 — Decision and risk engine

**Goal:** produce explainable, risk-aware decisions.
**Includes:** `strategy/`, `decision/`, `risk/`, the decision contract in
`app/services/decision_contract.py`.
**Exit:** explicit decision contract and no hidden required-field failures.
**Status:** complete.

### Phase 4 — Desktop terminal

**Goal:** expose market, analysis, portfolio, positions, and history in Qt.
**Includes:** `app/services/`, `app/models/`, `app/pages/`, `app/widgets/`,
`app/themes/`.
**Exit:** repeated refreshes show correct symbol, recommendation, and
lifecycle state.
**Status:** complete (BTCUSD/ETHUSD symbol-aware across panels).

### Phase 5 — Paper trading

**Goal:** test the trade lifecycle without real money.
**Includes:** `paper_trading/`, JSONL events/context, terminal paper controls
(`PAPER ENTRY`, `CLOSE PAPER`, `PARTIAL 50%`, `BREAK EVEN`), the
`ANALYSIS`/`PAPER` execution-mode selector, restart recovery, replay, CSV
export, and performance metrics.
**Exit:** entries, exits, restart recovery, replay, exports, and metrics pass.
**Status:** complete.

### Phase 6 — Research and strategy validation

**Goal:** collect context and evaluate strategies honestly.
**Includes:** `backtesting/` (runner, reports, validation, walk-forward
research matrix), `paper_trading/strategy_research.py`, per-strategy reports,
strategy tests, loaded candle datasets.
**Exit:** per-strategy samples meet minimums, costs are included, and
out-of-sample evidence supports any validation label.
**Status:** complete for tooling. Sample collection is ongoing; see Phase 9.

### Phase 7 — Terminal stabilization and manual decision support

**Goal:** make the terminal contract-safe and show only validated,
risk-limited recommendations for manual action.
**Includes:** decision contract validation, symbol-aware panels, GUI
distinction between market bias and executable signals, risk gates, audit
trail, operator docs.
**Exit:** every recommendation is explainable, fresh, risk-checked, and
auditable; repeated live refreshes on both symbols surface no hidden contract,
state, or symbol errors.
**Status:** stabilization complete; decision-support gates complete.
Ongoing validation of strategies continues under Phase 9/10.

## Active phases

### Phase 8 — Paper trading validation (controlled testing)

**Goal:** accumulate and quality-control a paper trade dataset; no real money.
**Includes:** `PAPER_MANUAL` vs `PAPER_SYSTEM` context separation, lifecycle
event storage, funding-goal display, validation targets and minimum-sample
rules.
**Exit:** enough closed paper trades exist, separated by source, to evaluate
each strategy under the Phase 9/10 criteria.
**Status:** complete. All Phase 8 engineering deliverables are in place:
paper engine, lifecycle, replay/exports/metrics, `PAPER_MANUAL` vs
`PAPER_SYSTEM` separation, risk gates (consecutive losses, daily loss), and
the consolidated exit-criteria checklist
(`python -m paper_trading.validation`, report saved to
`data/paper_trading/validation_report.json`). The exit criteria report
`NOT MET` until the live dataset reaches minimum sample — a data condition,
not missing functionality.

### Phase 9 — AI learning database and strategy evidence

**Goal:** record durable decision context per paper trade and turn it into
strategy evidence.
**Includes:** `data/paper_trading/decision_context.jsonl`, read-only
strategy research grouped by strategy and regime, counter-trend rejection for
breakout/FVG candidates, walk-forward research matrix, manual backtesting
workflow, the file-based learning database (`data/learning/`, one JSON
record per closed trade with joined market-state context via
`learning/context_join.py`: regime, indicators, orderbook), the
per strategy|regime evidence table with validation gates and the model
out-of-sample section (`python -m learning evidence`), chronological
walk-forward for the learning model and backtest trades
(`learning/walk_forward.py`,
`backtesting/fold_walk_forward.py`), the
backtest-vs-paper agreement table (`backtesting/evidence_comparison.py`,
run by every backtest launcher), and the terminal analytics panel
(`app/widgets/terminal/analytics_panel.py`, registry-driven phase
reports). Paper automation (`paper_trading/automation.py`, AUTO toggle)
scales PAPER_SYSTEM evidence collection deterministically.
**Exit:** each strategy has minimum-sample, positive-expectancy,
out-of-sample evidence under the current validation target (75% win rate,
minimum sample, realistic fees/slippage) before any "validated" label.
**Status:** substantial progress. Learning records, evidence grouping,
source comparison, and the research Naive Bayes model with threshold
buckets are delivered and tested. Both upstream trade feeds (SQLite
`trades` table and `completed_trades.jsonl`) are healed to per-symbol
lot math and write-time stamping makes new records correct at birth.
Remaining for Phase 9 exit: accumulate real trade samples until
per-strategy groups reach minimum sample (Trend Following|TRENDING_BULL
is closest at 26/30), then confirm evidence out-of-sample (Phase 10
entrance).

## Future phases (not started)

### Phase 10 — Statistical strategy validation

**Goal:** evaluate recorded paper-trade data by setup, symbol, timeframe, and
market regime before real-money reliance.
**Includes:** minimum sample per setup, win rate and expectancy, profit
factor and maximum drawdown, planned vs achieved R/R, fees and realistic
slippage, per-symbol performance, out-of-sample and replay validation,
consecutive-loss and daily-risk limits.
**Exit:** only setups meeting predefined statistical and risk thresholds
progress to live decision support.
**Status:** in progress (started 2026-09-17). First report delivered:
`learning/statistical_validation.py` — per strategy|regime minimum-sample
gate (>= 30 trades), 95% Wilson lower-bound significance gate against the
win-rate target, and an out-of-sample stability gate (chronological
walk-forward must clear 2+ OOS folds above the 55% chance floor). A group
is TRUSTED only when all three pass; registered in the analytics panel as
"Phase 10 - Statistical Validation". Current standing: no group trusted
yet — closest is Trend Following|TRENDING_BULL (26 trades, need 4 more
for minimum sample; Wilson bound still below target). Remaining:
per-symbol/timeframe cuts, planned-vs-achieved R/R, slippage and
drawdown stats.

### Phase 11 — Live decision support

**Goal:** present only validated real-time recommendations, risk limits, and
an audit trail supporting a manual user decision.
**Status:** not started.

### Phase 12 — Optional sandbox automation (explicit approval required)

**Goal:** only if separately and explicitly approved, test isolated execution
on a sandbox.
**Includes:** separate execution adapter, arming, reconciliation, kill switch,
limits, human override.
**Exit:** sandbox parity and failure-recovery gates pass; no production
access.
**Status:** not started. Requires explicit approval before any work begins.

### Phase 13 — Controlled pilot or manual-only completion

**Goal:** decide whether restricted automation is justified based on evidence.
**Includes:** allowlist, tiny limits, monitoring, stop conditions, review.
**Exit:** expand, remain manual-only, or retire automation based on evidence.
**Status:** not started.

## Standing constraints

- AEGIS never places live orders automatically. Live execution automation
  remains out of scope unless separately approved in a dedicated safety phase
  (Phase 12).
- No strategy is labelled "validated" or "profitable" without minimum sample,
  positive net expectancy after fees, controlled drawdown, realistic
  slippage, and out-of-sample confirmation.
