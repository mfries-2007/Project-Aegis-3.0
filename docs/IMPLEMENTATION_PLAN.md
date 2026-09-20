# AEGIS Implementation Plan

**Plan date:** 2026-09-20  
**Scope:** repository audit, `awesome-systematic-trading` research, and the
current AEGIS architecture  
**Primary objective:** make AEGIS trustworthy, reproducible, and useful as a
professional research and decision-support terminal before adding automated
trading capability.

This is an implementation plan, not a commitment to enable live trading.
Python remains the language, PySide6 remains the desktop UI, Delta remains an
adapter rather than a domain dependency, and manual-only operation remains a
valid final product.

## 1. Product target

AEGIS should become a local, event-driven crypto research and decision
terminal with four properties:

1. **Truthful data:** stale, missing, duplicated, malformed, or out-of-order
   data is detected and visible.
2. **Reproducible research:** every result can be regenerated from versioned
   data, code, parameters, and cost assumptions.
3. **Consistent behavior:** backtest, paper, demo, and future manual-live
   paths share the same decision and order-lifecycle semantics.
4. **Fail-closed operation:** risk, persistence, exchange, and execution
   failures cannot become success-shaped results.

The Bloomberg-inspired work should improve market discovery, workspaces,
alerts, and portfolio visibility. The NautilusTrader-inspired work should
improve event contracts, execution simulation, order lifecycle, and
reconciliation. Neither should be copied wholesale.

## 2. Non-negotiable constraints

- No strategy-to-live-order path is built or enabled without explicit Phase 12
  approval.
- No claim of profitability is made from win rate alone.
- No research result is accepted without fees, funding where applicable,
  spread, slippage, and a stated fill model.
- No new persistence mechanism is introduced without updating `Schema.md`.
- No UI widget reads storage or exchange state directly; it calls a service.
- No automatic model or threshold output changes trading behavior.
- No generated data, credentials, logs, builds, or stale worktree copies are
  treated as source.
- Every bug fix gets a regression test or a documented manual-only reason.

## 3. Delivery model

Work in small vertical slices. Each slice must update the affected code,
tests, `Progress.md`, and relevant contract/schema documentation. Use a
scheduled task for any backtest or profiling job expected to exceed five
minutes on the target laptop. Never run a heavy round while the full test
suite is running.

Each release has three gates:

| Gate | Meaning |
|---|---|
| Engineering | Code, unit tests, contract tests, and migration checks pass |
| Evidence | Results are reproducible and statistically honest |
| Safety | Failure, restart, kill-switch, and reconciliation drills pass |

## 4. Workstream 0 — Baseline and repository hygiene

**Priority:** immediate  
**Dependency:** none  
**Outcome:** a clean, repeatable baseline before feature work.

### Tasks

1. Establish a supported Python/Windows matrix. Reproduce the current pandas
   import crash under Python 3.14, then select and pin a stable supported
   runtime/dependency combination.
2. Split tests into offline default tests and explicit live/demo tests. No
   exchange call may happen during module import.
3. Add a clean-room bootstrap command that creates the environment, validates
   dependencies, runs compile checks, runs offline tests, and starts a headless
   smoke test.
4. Audit `.gitignore` and remove generated artifacts from source boundaries:
   logs, databases/WAL files, progress files, PDFs, build outputs, temporary
   scripts, and the stale `.freebuff` mirror.
5. Record the baseline test count, runtime, memory usage, and backtest timing.
6. Make `Phases.md` the only status source. Update `README.md`,
   `current_task.md`, `Progress.md`, and
   `docs/REAL_MONEY_READINESS.md` to reference it instead of repeating
   contradictory statuses.

### Acceptance criteria

- Clean-room startup succeeds on the documented runtime.
- Offline tests complete without exchange credentials.
- Live/demo tests are skipped with an explicit reason when credentials are
  absent.
- `git diff --check` and source-tree hygiene checks pass.
- Documentation has one consistent phase status.

## 5. Workstream 1 — Contract and failure-surface hardening

**Priority:** P0/P1  
**Dependency:** Workstream 0  
**Outcome:** failures are explicit, typed, visible, and testable.

### Tasks

1. Add contract tests for `decision_contract.py`,
   `terminal_state_service.py`, `MarketStateService`, paper entry/close, and
   order-manager boundaries.
2. Test empty, malformed, stale, partial, symbol-mismatched, and
   disconnected market responses.
3. Add explicit `DataHealth` and `ExecutionHealth` states:
   `LIVE`, `DEGRADED`, `STALE`, `DISCONNECTED`, `ERROR`.
4. Replace broad catches on order, fill, risk, and persistence paths with
   typed exceptions. Keep best-effort behavior only for notifications and
   optional analytics.
5. Ensure analysis mode is read-only and paper/demo/manual sources remain
   impossible to mix accidentally.
6. Add structured error codes and user-visible messages without exposing
   credentials or signed payloads.

### Acceptance criteria

- Every required decision field has a contract test.
- Stale data cannot render as live or produce an execution-ready decision.
- A failed persistence or risk operation is visible and audited.
- Analysis refreshes never mutate paper or demo state.

## 6. Workstream 2 — Canonical event model and persistence

**Priority:** P0/P1  
**Dependency:** Workstream 1  
**Outcome:** all modes can share durable, replayable lifecycle semantics.

### Canonical events

Define typed versioned events for:

`Clock`, `MarketData`, `CandleClosed`, `DecisionProduced`, `RiskChecked`,
`OrderIntent`, `OrderSubmitted`, `OrderAccepted`, `OrderRejected`,
`OrderCancelled`, `PartialFill`, `Fill`, `PositionChanged`, `FundingApplied`,
`RiskBlocked`, `DataHealthChanged`, and `ReconciliationResult`.

Each event must contain:

- `event_id`
- `sequence`
- `schema_version`
- `source`
- `symbol`
- `source_timestamp`
- `received_timestamp`
- `correlation_id`
- payload

### Tasks

1. Add a typed event package without breaking existing JSONL readers.
2. Add adapters from existing paper, demo, backtest, and execution records.
3. Implement single-writer locking, flush/fsync policy, atomic rotation, and
   malformed-line quarantine.
4. Add a reconciliation command comparing SQLite, JSONL, paper state,
   journal chains, and exchange snapshots.
5. Make projections rebuildable: orders, positions, PnL, exposure, and
   analytics can be recreated from events.
6. Add migrations and schema-version checks before reading persisted records.

### Acceptance criteria

- Kill/restart recovery reproduces positions, balances, orders, and journal
  hashes.
- Duplicate and out-of-order events are rejected or safely ignored with an
  audit record.
- Rebuilding projections from the event log matches live projections.
- Existing records migrate without silent field invention.

## 7. Workstream 3 — Money, market-data, and exchange correctness

**Priority:** P0/P1  
**Dependency:** Workstream 2  
**Outcome:** calculations match venue rules and bad data cannot contaminate
research.

### Tasks

1. Centralize price, quantity, tick, lot, notional, fee, and funding math.
   Use `Decimal` or integer ticks at exchange boundaries.
2. Validate OHLCV data for duplicates, gaps, impossible values, timezone
   errors, timestamp ordering, symbol mismatches, and incomplete candles.
3. Add a dataset manifest containing file hashes, exchange, symbol metadata,
   timezone, time range, code commit, and cost model.
4. Add Delta adapter capabilities for product metadata, fee schedules,
   funding, order status, fills, open orders, positions, and balances.
5. Implement startup/reconnect reconciliation with explicit `UNKNOWN`,
   `LOCAL_ONLY`, `EXCHANGE_ONLY`, and `MATCHED` states.
6. Add exchange failure simulations: timeout, duplicate response, reject,
   partial fill, disconnect, stale order, and reconnect.
7. Make the canonical backtest input a typed columnar/vectorized candle
   object. Convert raw JSON/JSONL records once at the loader boundary and
   prohibit per-candle DataFrame/NumPy reconstruction. Preserve the raw
   archive and record both raw and normalized-array hashes in the manifest.

### Acceptance criteria

- Lot/tick/fee tests cover BTCUSD and ETHUSD boundaries.
- A backtest cannot produce an approval report from invalid or incomplete
  candle data.
- Reconciliation identifies and displays mismatches without silently repairing
  them.
- Testnet and production configurations cannot be confused by defaults.
- Vectorized and reference candle paths produce identical indicator and
  decision outputs under parity tests.

## 8. Workstream 4 — Research truth and experiment registry

**Priority:** P0/P2  
**Dependency:** Workstreams 0–3  
**Outcome:** strategy research becomes comparable, auditable, and resistant to
   overfitting.

### Tasks

1. Create immutable experiment runs with:
   `experiment_id`, strategy, symbol, timeframe, dataset manifest, commit,
   parameters, random seed, fee/funding/spread/slippage/fill model, train
   period, validation period, OOS period, and result status.
2. Retain every run; make `*_latest.json` a pointer, not the only artifact.
3. Add purged and embargoed walk-forward validation and nested parameter
   selection.
4. Add bootstrap confidence intervals, Monte Carlo trade-order reshuffling,
   drawdown confidence, tail-loss analysis, and multiple-testing warnings.
5. Replace universal win-rate approval with:
   minimum sample, uncertainty bound, positive net expectancy, profit factor,
   drawdown/tail limits, stability across periods/regimes, and untouched OOS.
6. Compare against baselines: buy-and-hold, no-trade, simple trend, and
   fee-only/null models.
7. Keep SIGNAL, PAPER, and automated DEMO results separate and display
   missing-context and sample-coverage rates.
8. Add purged and embargoed walk-forward evaluation, Monte Carlo trade-order
   reshuffling, bootstrap confidence intervals, deflated Sharpe analysis,
   multiple-testing warnings, parameter sensitivity maps, regime-transition
   cuts, strategy decay monitoring, and explicit baseline comparisons.

### Research-validity feature order

The features above must be implemented in this order:

1. Dataset manifests and experiment registry.
2. Buy-and-hold, no-trade, simple-trend, random-entry, and fee-only baselines.
3. Purged and embargoed walk-forward testing.
4. Monte Carlo trade-order reshuffling.
5. Bootstrap confidence intervals.
6. Parameter sensitivity maps.
7. Multiple-testing warnings and deflated Sharpe ratio.
8. Regime-specific and regime-transition analysis.
9. Post-publication/deployment decay analysis.

The registry must exist before sensitivity or multiple-testing reporting;
otherwise AEGIS cannot know how many experiments were tried.

### Phase A — Available now; harden before trusting

1. Existing chronological walk-forward
2. Existing regime grouping
3. Existing Wilson lower-bound analysis
4. Existing out-of-sample reporting
5. Existing fee-aware metrics

### Phase B — Build next

1. Dataset manifests and experiment registry
2. Baseline strategies
3. Purged and embargoed walk-forward
4. Bootstrap confidence intervals
5. Monte Carlo trade-order analysis

### Phase C — Add after the registry exists

1. Parameter sensitivity maps
2. Multiple-testing warnings
3. Deflated Sharpe ratio
4. Strategy decay monitoring
5. External publication comparison

### Acceptance criteria

- Every report is reproducible from its manifest.
- No strategy can receive `TRUSTED` from in-sample results alone.
- Reports distinguish `INSUFFICIENT_DATA`, `REJECTED`, `DEGRADED`, and
  `TRUSTED`.
- Results show net returns, fees, funding, slippage, drawdown, exposure, and
  uncertainty.

## 9. Workstream 5 — Backtest performance and deterministic replay

**Priority:** P0  
**Dependency:** Workstream 4 contracts; can profile in parallel after
Workstream 0  
**Outcome:** reliable runtime without changing decisions.

### Tasks

1. Instrument data loading, indicators, structure detectors, strategies,
   risk, reporting, and persistence separately.
2. Capture per-candle and per-stage timing, allocation counts where practical,
   and memory peaks.
3. Fix the measured O(n²) or growing-cost hotspot; do not alter semantics as
   an optimization shortcut.
4. Keep full-pipeline A/B parity against the legacy path.
5. Add deterministic replay with pause, step, speed, and “known at this time”
   data boundaries.
6. Add a reduced benchmark dataset for CI and a full scheduled benchmark for
   release validation.

### Acceptance criteria

- Decision rows and trades remain equivalent before and after optimization.
- Runtime improvement is measured on the full launcher, not extrapolated from
   a small sample.
- Memory stays within the documented target machine budget.
- Replay never exposes future candles, future indicators, or future fills.

## 10. Workstream 6 — Unified event-driven trading kernel

**Priority:** P1  
**Dependency:** Workstreams 2–5  
**Outcome:** one behavior model for backtest, paper, demo, and future manual
execution.

### Tasks

1. Introduce `Strategy`, `RiskModel`, `ExecutionModel`, `Portfolio`,
   `Clock`, and `VenueAdapter` interfaces.
2. Route existing paper and backtest flows through the canonical event bus.
3. Build a deterministic simulated exchange supporting:
   spread, latency, maker/taker fees, funding, slippage, partial fills,
   queue position, non-fills, cancel/replace, reduce-only, rejects, and
   disconnects.
4. Add order lifecycle state machines and idempotent client order IDs.
5. Add dead-letter handling and an operator-visible unknown-state workflow.
6. Keep the Delta implementation behind the venue adapter.

### Acceptance criteria

- A strategy produces the same decision semantics across paper and replay.
- Simulated fills and PnL are reproducible from seed and manifest.
- Partial fills, cancels, rejects, and reconnects are tested.
- No strategy module imports the production execution adapter.

## 11. Workstream 7 — Bloomberg-style terminal depth

**Priority:** P2  
**Dependency:** Workstreams 1–6  
**Outcome:** faster discovery and better human decision quality.

### Tasks

1. Add dockable saved workspaces, multi-monitor support, keyboard navigation,
   symbol search, watchlists, linked panels, and indicator templates.
2. Add synchronized multi-timeframe charts with drawing and annotation tools.
3. Add time-and-sales, configurable depth, spread, imbalance, VWAP, volume
   profile, open interest, funding, basis, and liquidation panels where the
   provider supports them.
4. Add a screener ranking symbols by liquidity, volatility, spread, funding,
   regime, volume anomaly, and setup readiness.
5. Add alerts for price, indicators, regime changes, stale data, funding,
   risk limits, order events, and strategy state.
6. Add a research notebook/report view linking chart snapshot, decision
   explanation, inputs, order lifecycle, and outcome.
7. Add a prominent data-health/risk-health banner to every live workspace.

### Acceptance criteria

- Saved layouts restore correctly.
- Linked panels always refer to the selected symbol/timeframe.
- Alert deduplication, throttling, acknowledgement, and persistence work.
- Stale/disconnected data is visually distinct and never presented as live.

## 12. Workstream 8 — Portfolio and risk center

**Priority:** P1/P2  
**Dependency:** Workstreams 2, 3, and 6  
**Outcome:** decisions are evaluated at portfolio level, not trade level only.

### Tasks

1. Add exposure by symbol, side, strategy, regime, and correlation cluster.
2. Add margin utilization, liquidation distance, turnover, realized and
   unrealized PnL, fee/funding drag, drawdown, streaks, and concentration.
3. Add scenario shocks for gaps, volatility expansion, spread widening,
   funding spikes, exchange outage, and correlated BTC/ETH movement.
4. Add pre-trade and post-trade portfolio limits.
5. Add daily operator summaries and reviewable risk runbooks.

### Acceptance criteria

- Portfolio totals reconcile with positions and fills.
- Risk blocks are fail-closed, visible, and audited.
- Scenario results are reproducible and clearly labelled as hypothetical.

## 13. Workstream 9 — ML and evidence presentation

**Priority:** P2  
**Dependency:** Workstream 4  
**Outcome:** ML supports research without becoming an unearned trading oracle.

### Tasks

1. Surface model version, training time, sample size, OOS metrics, null-model
   comparison, drift, calibration, and kept-vs-updated verdict in analytics.
2. Require a model to beat null and baseline models across repeated OOS folds.
3. Display feature coverage, missing values, label quality, and drift.
4. Keep the model advisory-only until it passes predefined evidence gates.
5. Add a manual review record whenever a model or threshold is accepted,
   rejected, or kept.

### Acceptance criteria

- The UI never shows a model confidence without sample size and OOS context.
- Drift or insufficient data visibly reduces trust rather than silently
  changing execution.
- Training is reproducible from an experiment manifest.

## 14. Workstream 10 — Safety rehearsal and controlled deployment

**Priority:** only after explicit approval  
**Dependency:** all prior workstreams and Phase 10 evidence  
**Outcome:** decide between manual-only operation and a tightly bounded
   sandbox/pilot.

### Tasks

1. Rehearse kill switch, dead-man switch, restart, disconnect, order reject,
   partial fill, and exchange/local-state mismatch on testnet.
2. Verify risk gates on every order, not only on strategy entry.
3. Confirm credential scopes and environment isolation.
4. If approved, allowlist symbols, cap size and positions, require manual
   confirmation, and define automatic stop conditions.
5. Review every rung of any capital ladder manually; no automatic promotion.

### Exit choices

- Remain a manual decision-support terminal.
- Continue demo/testnet evidence collection.
- Run a micro-live pilot only with explicit approval and all safety gates
  passing.
- Retire or pause automation if evidence or operations degrade.

## 15. Milestone sequence

| Milestone | Included work | Must not start before |
|---|---|---|
| M0 Baseline | Environment, clean tree, docs/status, offline tests | None |
| M1 Trust core | Contracts, data health, typed failures, persistence repair | M0 |
| M2 Research truth | Manifests, data QA, costs, experiment registry, validation | M1 |
| M3 Replay core | Profiling, deterministic replay, event model, simulated exchange | M2 |
| M4 Operator terminal | Workspaces, alerts, screener, tape/depth, risk center | M3 |
| M5 Evidence ML | Model health, drift, calibration, advisory presentation | M2 |
| M6 Controlled decision | Testnet drills and manual-live support | M1–M5 |
| M7 Optional sandbox | Explicit approval, bounded automation only | M6 + evidence gates |

## 16. First implementation sprint

The first sprint should be deliberately narrow:

1. Document and reproduce the Python/pandas test crash.
2. Add an offline test command and prevent import-time exchange calls.
3. Add decision and terminal-state contract tests.
4. Add a market-data health model and stale-data UI state.
5. Create a dataset manifest for the next four-launcher round.
6. Add stage timing to the backtest engine and run one scheduled instrumented
   round.
7. Reconcile phase statuses and publish the round’s failure analysis.

Do not add new indicators, ML features, live order wiring, or additional
strategy families in this sprint.

## 17. Release definition

A release is trustworthy only when:

- clean-room startup and restart recovery pass;
- offline tests pass and live tests are explicitly isolated;
- data quality and freshness are visible;
- every decision/order can be reconstructed from versioned inputs;
- costs and fill assumptions are explicit;
- backtest, paper, demo, and replay use compatible events;
- risk and persistence failures fail closed;
- reports distinguish insufficient evidence from strategy failure; and
- no production execution capability is enabled by default or by missing
  configuration.
