# AEGIS Audit and Upgrade Roadmap

This document records the repository-wide audit performed on 2026-09-20 and
turns it into an implementation order. It deliberately separates confirmed
problems from product ideas. Generated folders such as `.venv/`, `build/`,
`dist/`, and the stale `.freebuff/worktrees/` mirror are not application
source and should not be treated as a second implementation.

## Executive assessment

AEGIS already has a strong foundation: a desktop terminal, market and
indicator pipeline, explainable decisions, paper trading, backtesting,
learning records, risk gates, demo execution, exports, and a kill switch.
The next stage should not be “add more indicators.” It should make the system
trustworthy under bad data, restarts, slow jobs, partial exchange failures,
and statistically weak evidence.

The current evidence is not ready for real-money use. The latest repository
handoff reports all four launcher runs losing, with swing losses dominated by
Trend Following and scalp losses dominated by fees. The learning sample is
also too small for a predictive model or a setup-level claim. These are useful
diagnostics, not a reason to lower the validation bar.

## Confirmed corrections and risks

### P0 — Resolve before new trading features

1. **Make the test environment reliable.** The full pytest collection
   currently ends in a Windows access violation while importing pandas through
   Python 3.14. `compileall` passes, but a green syntax check is not a green
   test suite. Reproduce this in a clean supported environment, pin a
   compatible Python/dependency matrix, and make tests that require live
   credentials explicit opt-ins rather than import-time failures.
2. **Clean the working tree boundary.** The local folder contains generated
   PDFs, logs, output files, database WAL/SHM files, progress snapshots,
   expanded candle datasets, and a temporary analysis script alongside source
   changes. Keep runtime data outside the source checkout or verify ignore
   rules, and never commit the `.freebuff` mirror or generated trading data.
3. **Reconcile status documentation.** `README.md`, `Phases.md`,
   `current_task.md`, and `docs/REAL_MONEY_READINESS.md` disagree about Phase
   9/10/11/12 status and whether validation/risk work is complete. The
   real-money guide also says Step 1 “needs implementation” while later text
   says structured exports already exist. Establish one status source and
   generate summaries from it.
4. **Replace the hard 80% win-rate rule with a risk-adjusted approval policy.**
   Win rate alone is vulnerable to payoff-ratio and sample-size distortion.
   Require minimum observations, Wilson or Bayesian uncertainty bounds,
   positive net expectancy after fees/funding/slippage, profit factor,
   max drawdown, tail loss, stability across time/regime, and a genuinely
   untouched out-of-sample period. Keep 80% as an optional strategy target,
   not a universal definition of safety.
5. **Finish performance investigation before claiming speedups.** The handoff
   reports 86–110 minute launcher runtimes and 2–3x per-candle growth despite
   vectorization. Add profiled checkpoints by stage (data, indicators,
   structure, strategies, reporting), then fix the measured hotspot. Do not
   optimize by changing decision semantics; retain the existing parity test.
6. **Correct strategy conclusions from the latest round.** Require fee-aware
   acceptance criteria. Disable or quarantine configurations that lose after
   costs, especially the swing Trend Following path and fee-sensitive scalp
   paths, until their failure modes are explained. Re-run a clean baseline
   versus the new geometry with identical data, timestamps, and cost model.

### P1 — Reliability and correctness

1. Add contract tests for `decision_contract.py` and
   `terminal_state_service.py`, including missing/stale data, partial
   exchange responses, symbol changes, restart recovery, and analysis-mode
   non-mutation.
2. Add an explicit event ID, sequence number, source timestamp, receive
   timestamp, and schema version to every market, decision, order, fill, and
   lifecycle event. Reject out-of-order state transitions instead of silently
   overwriting them.
3. Make JSONL persistence crash-safe: single-writer locking, flush/fsync
   policy, atomic rotation, startup repair/quarantine of malformed lines, and
   a reconciliation command that compares JSONL, SQLite, paper state, and
   journal chains.
4. Make exchange state reconciliation first-class. On startup and after
   reconnect, compare local orders/positions/balances with the exchange,
   classify unknown or stale orders, and require explicit operator approval for
   any repair.
5. Centralize decimal/lot/tick/funding/fee arithmetic. Use `Decimal` or
   integer ticks for money and prices at exchange boundaries, and test
   rounding, minimum notional, reduce-only, partial fills, and fee currency.
6. Replace broad best-effort catches on trading-critical paths with typed
   errors and visible degraded states. Alerts may be best-effort, but an
   order, fill, persistence, or risk failure must never become a success-shaped
   fallback.
7. Add static quality gates: Ruff, mypy or pyright, dependency audit, secret
   scanning, coverage thresholds, and a CI matrix for the supported Python and
   Windows versions.

### P2 — Research validity

1. Build a dataset manifest for every backtest: candle file hashes, timezone,
   exchange, symbol metadata, fee schedule, slippage model, funding model,
   code commit, parameters, and random seed.
2. Detect and report gaps, duplicates, impossible OHLC values, timestamp
   discontinuities, look-ahead leakage, and survivorship/selection bias before
   a run is allowed to produce an approval report.
3. Add purged and embargoed walk-forward validation, nested parameter
   selection, Monte Carlo trade-order reshuffling, bootstrap confidence
   intervals, and deflated-Sharpe/multiple-testing warnings.
4. Treat all experiment outputs as immutable runs in an experiment registry.
   Never overwrite `*_latest.json` without retaining the run ID and lineage.
5. Compare paper, signal, and automated demo sources separately and show
   selection bias, missing-context rate, data freshness, and sample coverage
   beside every metric.

6. Add Monte Carlo trade-order reshuffling, bootstrap confidence intervals,
   deflated Sharpe ratio, multiple-testing warnings, parameter sensitivity
   maps, regime-transition cuts, strategy decay monitoring, and explicit
   comparisons against buy-and-hold, no-trade, simple-trend, random-entry,
   and fee-only baselines.

### Research-validity delivery phases

#### Phase A — Available now; harden before trusting

1. Existing chronological walk-forward
2. Existing regime grouping
3. Existing Wilson lower-bound analysis
4. Existing out-of-sample reporting
5. Existing fee-aware metrics

#### Phase B — Build next

1. Dataset manifests and experiment registry
2. Baseline strategies
3. Purged and embargoed walk-forward
4. Bootstrap confidence intervals
5. Monte Carlo trade-order analysis

#### Phase C — Add after the registry exists

1. Parameter sensitivity maps
2. Multiple-testing warnings
3. Deflated Sharpe ratio
4. Strategy decay monitoring
5. External publication comparison

## NautilusTrader-inspired upgrades

These should be adopted as patterns, not as a wholesale language rewrite.
Python remains the stack language.

### Event-driven trading kernel

- Introduce typed domain events for `MarketData`, `Signal`, `Order`,
  `OrderAccepted`, `Fill`, `PositionChanged`, `RiskBlocked`, and `Clock`.
- Route live, paper, and backtest modes through the same strategy interface
  and event sequence so behavior cannot drift between modes.
- Add deterministic simulated exchange models for latency, partial fills,
  queue position, maker/taker fees, funding, rejects, cancel/replace, and
  disconnects.
- Use an append-only event bus plus projections for positions, PnL, orders,
  and analytics; make projections rebuildable from the event log.
- Add adapter interfaces so Delta is one venue implementation rather than a
  dependency spread through decision and UI code.

### Professional execution controls

- Pre-trade and post-trade risk checks with portfolio, symbol, strategy, and
  daily budgets.
- Idempotent client order IDs, cancel/replace state machines, dead-letter
  handling, reconciliation, and explicit unknown-state UI.
- Slippage and latency telemetry from signal timestamp through exchange fill.
- Dead-man switch, session timeout, credential scope checks, and a separate
  demo/testnet profile that cannot silently point at production.

## Bloomberg Terminal-inspired upgrades

### Market workspace

- Dockable multi-monitor layouts with saved workspaces and keyboard-first
  navigation.
- Symbol search, watchlists, synchronized multi-timeframe charts, drawing
  tools, indicator templates, and linked panels.
- Time-and-sales tape, configurable order-book depth, spread, imbalance,
  volume profile, VWAP, open interest, funding, liquidation data, and basis.
- Alerts for price, indicator, regime, spread, volatility, funding, data
  staleness, risk limits, and strategy state.

### Research and discovery

- A market screener ranking symbols by volatility, liquidity, trend, funding,
  spread, volume anomaly, and setup readiness.
- Economic/news/calendar integration behind a provider interface, with source,
  timestamp, confidence, and stale-data labels.
- Replay mode with a clock, pause/step controls, and “what was known then?”
  views to prevent hindsight contamination.
- Strategy notebook/report view linking a decision to its chart snapshot,
  inputs, explanation, order lifecycle, and final outcome.

### Portfolio and risk center

- Real-time exposure by symbol, direction, strategy, regime, and correlation
  cluster; include margin utilization and liquidation distance.
- Equity curve, realized/unrealized PnL, fee/funding drag, drawdown,
  concentration, turnover, hit rate, expectancy, and tail-loss dashboards.
- Scenario shocks for price gaps, volatility expansion, spread widening,
  funding spikes, exchange outage, and correlated BTC/ETH moves.
- Operator runbooks and a prominent data-health/risk-health banner; stale or
  disconnected data must never look live.

## Recommended delivery order

### Release A — Trust and cleanup

Stabilize the Python environment, clean generated artifacts, reconcile docs,
add contract tests, harden persistence/reconciliation, and make data-health
states visible. Exit only when the targeted test suite and a clean-room smoke
test pass.

### Release B — Research truth

Ship dataset manifests, data-quality gates, immutable experiment runs,
cost/funding models, purged walk-forward validation, and the profiled
backtest-performance fix. Re-run all four launchers and publish a failure
analysis before changing strategy rules.

### Release C — Event-driven core

Unify paper/backtest/demo event contracts, introduce the simulated exchange,
and isolate venue adapters. Add deterministic replay and lifecycle
reconciliation before any live decision path is considered.

### Release D — Terminal depth

Add workspaces, screener, alerts, tape/depth/flow panels, portfolio risk
center, and linked research reports. These features should consume the
validated event/projection layer rather than read files directly.

### Release E — Controlled deployment

Only after repeated out-of-sample evidence, demo parity, operational
reconciliation, kill-switch drills, and explicit user approval should any
capital-bearing path be considered. Manual-only operation remains a complete
and valid product outcome.

## Definition of a trustworthy release

- Clean-room startup and restart recovery succeed.
- No stale or partial market data is presented as current.
- Every decision and order is reproducible from versioned inputs.
- Paper, demo, and backtest results use the same event semantics.
- Costs include fees, funding, spread, slippage, and realistic fills.
- Risk blocks are fail-closed, visible, audited, and tested.
- The report distinguishes “insufficient evidence” from “bad strategy.”
- No production execution capability is enabled by a default or a missing
  configuration value.
