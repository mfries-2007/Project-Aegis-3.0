# AEGIS project status and implementation roadmap

**Snapshot:** 2026-10-20. This is the single current summary of implementation status, evidence, and prioritized work. It does not replace the product requirements, technical contracts, historical evidence, or signed operator decisions listed at the end. Recheck runtime and venue facts before acting; this document is not an order authorization.

## Executive status

AEGIS is a local Python/PySide6 crypto analysis, research, risk, and trading-support desktop application. The repository includes exchange data/account integrations, strategy and decision engines, risk checks, paper/demo workflows, historical backtests, learning/evidence tooling, and a terminal UI. **It has not established a profitable real-money strategy, and it is not approved for unattended live trading.** The operator's current documented live route requires human typed confirmation per order; any conflicting scope, date, seed, or cap in older documents must be resolved in the operator pack before live use.

| Area | Current status | Evidence / caveat |
|---|---|---|
| Core app and trading support | Implemented; see phase source | `Phases.md`, `Architecture.md`, `API-Contracts.md` |
| Paper, backtest, and evidence tooling | Implemented, but evidence/sample exit criteria remain incomplete | `Phases.md`, `Testing.md`, `DATA_ACCRUAL_PLAN.md` |
| Live order safety path | Manual-confirm path and offline tests exist; no live venue order was used in validation here | `execution/live_scope.py`, `app/services/execution_safety_service.py`, `tests/test_manual_live_order_service.py` |
| Live policy | Manual confirmation per order; automated live trading is not authorized by the recorded deviation | `Phases.md`, `OPERATOR_PACK_2026_10_15.md`; dated amendments and limits still need final reconciliation |
| Strategy profitability | **Not demonstrated** for current XRP order-block candidates | Current local XRP exports are dirty-tree runs; metrics below; intervals include zero |
| Venue/live operation | Not verified in this review | No Delta account, private key, live order, or authenticated live probe was used |
| Leverage | Risk engine documents a 100x ceiling; it is not a target or proof of venue setting | No leverage-setting request found in the inspected order payload/client path; venue setting remains unverified |

## Product and architecture summary

- **Product job:** explainable market analysis and trade decision support, trade/risk lifecycle visibility, paper trading, research, and evidence collection. No guaranteed returns or guaranteed win rate.
- **Runtime:** local Windows/Python desktop UI, with services for market data, analysis/decision, risk and execution, paper/demo, portfolio/positions, persistence, and research. See `Architecture.md` and `API-Contracts.md` for system boundaries.
- **Data:** local market archives, JSON/JSONL and SQLite stores. Treat `DATA_STORAGE.md` and `Schema.md` as the storage/schema authorities before changing persisted records.
- **Core safety shape:** analysis/readiness is not a fill; paper/demo is not live; a typed per-order approval is not unattended authorization; a backtest is not venue proof.

## Implementation delivered

The phase-by-phase delivery ledger remains `Phases.md`; this summary avoids replacing its definitions. The repository contains:

1. Exchange/instrument data services, analysis and strategy engines, decision contracts, risk and execution gates, terminal UI, and persistent market/trade state.
2. Paper lifecycle, risk-aware position management, replay/reporting, backtest exports, fee-aware trade accounting, and strategy-level research.
3. Learning/evidence pipelines with minimum-sample and out-of-sample concepts; evidence adequacy still depends on fresh, consistent samples.
4. A bounded live manual-order path with ticket geometry checks, exact typed confirmation, a one-lot cap, quote freshness/drift checks, position verification, protective exits, and a flatten attempt if protective exits cannot be confirmed. These are code-path properties and offline tests, not proof of broker execution.
5. A manual live-order path now applies the configured active-wallet allocation before risk sizing. Offline tests assert the configured amount is used and zero/invalid allocations refuse. This does not establish that a live Delta account is correctly configured or that a proposed order fits every limit.
6. Scope code accepts XRPUSD, DOGEUSD, and ETHUSD in SCALP and SWING with Order Block as the only live strategy marker. However, current strategy configuration disables Order Block for DOGE and ETH in both modes. Those four symbol/mode cells therefore have no active Order Block opening route; do not mistake broad scope constants for enabled strategies.

**Do not infer clean completion from this list:** the working tree is shared and dirty, and some existing backtest artifacts were generated from a dirty or older fingerprint. Any release/readiness claim needs a clean, reproducible run against the current source and exact data manifest.

## Latest XRP strategy evidence available in this checkout

The local `XRPUSD_*_latest.json` exports declare taker entry and exit, no Scalper Offer. They are marked `dirty=true`; the working tree and source fingerprints do not provide clean current-code validation. Summary figures are in each export. Strategy-level bootstrap values below were recalculated offline from its closed-trade summaries with the repository's 10,000-resample helper; values are account-currency PnL per trade, not R.

| Cell / route | Trades | Win rate | Net expectancy | 95% bootstrap interval | P(expectancy <= 0) | Assessment |
|---|---:|---:|---:|---:|---:|---|
| XRP SCALP, Order Block | 39 | 23.1% | -0.509/trade | [-1.526, 0.590] | 0.8227 | Negative point estimate; chronological thirds deteriorate; fail |
| XRP SWING, Order Block | 17 | 35.3% | +0.075/trade | [-1.699, 1.889] | 0.4361 | Below 20-trade bootstrap minimum; wide interval; unproven |

The aggregate exports are also not a go signal: SCALP has 43 trades, 23.26% win rate, expectancy -0.568, PF 0.685, net -24.43 on a $100 backtest start; SWING has 36 trades, 33.33% win rate, expectancy -0.013, PF 0.992, net -0.47. Their 95% expectancy intervals include zero. A potentially positive point estimate, a profitable fold, or more trades alone is not evidence of a durable edge.

**Conclusion:** no current XRP strategy is demonstrated profitable enough for real-money automated deployment. Do not optimize repeatedly against the same holdout until a desired win rate appears; that is overfitting, not validation.

## Prioritized implementation roadmap

### P0: Establish one trusted readiness baseline

- Reconcile `Phases.md`, the signed `OPERATOR_PACK_2026_10_15.md`, the draft pack, `config/exec_policy.py`, `execution/live_scope.py`, and `config/strategy_config.py`. Record one exact current scope, strategy, execution mode, manual/automation policy, seed/allocation, and risk caps. Keep earlier decisions as history, explicitly mark what is superseded, and do not infer operator consent from code or a draft.
- Clarify the different thresholds across PRD/phase/go-live materials (75% reporting/validation target versus 80% OOS go-live gate), sample minimums, required windows, and expectancy uncertainty. Publish one binding acceptance rule without promising profitability.
- Re-run baseline tests and fresh exports on the exact current source/data. Record source fingerprint, candle manifest/hash, cost assumptions, exit model, and outputs. A dirty fingerprint is research output, not release evidence.
- Verify the active-wallet amount and staleness/reconfirmation state through the UI/config; offline test coverage does not verify a live balance.

**Exit:** coherent current operator pack and policy; reproducible clean-code artifacts; explicit open blockers and no contradictory ready claim.

### P0: Find or reject an XRP edge without holdout leakage

- Start with XRP SCALP and SWING separated by strategy, mode, direction, regime, and session. Diagnose fee share, stop/target geometry, adverse selection, invalid setup reasons, and threshold effects using the current ledgers; do not change multiple factors at once.
- If a code/strategy change is justified, record the hypothesis and parameters before fitting. Tune only on training/inner folds; freeze the candidate; evaluate on chronological untouched data with purge/embargo appropriate to holding time, realistic taker fees/slippage, conservative stop-first handling, and adverse-market/stress windows.
- Report per-cell trade count, win rate and uncertainty, net expectancy and 95% interval, probability expectancy is non-positive, profit factor, max drawdown, fee share, and fold-by-fold OOS results against no-trade and relevant baselines. Include at least three disjoint chronological windows and do not pool incompatible configs.
- If a candidate fails the pre-registered rule or lacks enough trades, label it **unproven/fail**, keep it out of live routing, and gather fresh evidence or stop. Do not enter a cycle of changing parameters until the holdout passes.

**Exit:** strategy-specific, current-fingerprint evidence passes the project's reconciled acceptance rule. If no candidate passes, the correct outcome is no live strategy.

### P0: Confirm broker and risk behavior without placing live orders

- Verify environment selection, arming/kill-switch fail-closed behavior, key permissions, product ID, quote freshness, wallet and position reads, order-size precision, bracket semantics, cancellation/flatten behavior, and audit trail on sandbox/testnet or controlled mocks.
- Verify the approved allocation is the exact balance passed to live risk sizing; verify one-lot, one-open-position, per-trade risk, daily drawdown, loss streak, notional, and liquidation guards against the venue's actual instrument spec.
- Confirm Delta's actual leverage setting/tier through an authoritative account/product read. The code's 100x risk ceiling is not evidence the venue is set to 100x, nor a recommendation to use it. Never silently set leverage or size from the maximum.
- Exercise stale and failed reads, rejected orders, partial fills, missing stop/target IDs, process/network failure, kill-switch activation, and restart recovery. Any ambiguity or unverified exposure blocks entries.

**Exit:** repeatable end-to-end sandbox/testnet proof, audit IDs and order state reconcile, all failure cases refuse or enter the documented safe recovery path. No production order is needed for this software validation.

### P1: Controlled manual pilot only if independently approved

- A fresh operator Go/No-Go must resolve the signed scope/caps and explicitly authorize the exact live behavior. Current recorded deviation is per-order manual confirmation, not unattended real-money automation.
- Start only after P0 strategy and execution gates pass; confirm sufficient funded amount for venue minimum lot plus fees and loss buffer. Use the explicitly approved allocation, one lot/position maximum, and stops/limits as approved. Do not treat the 100x cap as required leverage.
- Review every order/fill/protective exit and reconcile the ledger before the next order. A safety anomaly, missing protection, stale data, daily stop, or loss-streak stop ends the session.

**Exit:** signed operator review of complete pilot records; expansion needs its own evidence and risk approval. This roadmap does not itself grant authorization.

### P2: Expand symbol/mode coverage and research reliability

- Keep XRP, DOGE, and ETH evidence separate by strategy and mode; do not enable DOGE/ETH Order Block unless a justified code/config change and evidence support it. Scope permission alone is not strategy eligibility.
- Complete condition coverage, OOS/leakage checks, paper/demo sample accrual, and measurable uptime/throughput gates. Distinguish generated candidates, accepted decisions, submitted orders, fills, closed trades, and validated evidence.
- Add missing quality gates from `Testing.md` (lint/type-check/coverage and UI/headless contract coverage) where compatible with project constraints; run before long research rounds/releases.

## Governance and documentation map

Keep these base sources authoritative and update them when their subject changes:

| Source | Authority |
|---|---|
| `PRD.md` | Product scope, users, requirements, non-goals |
| `Design.md` | UI system |
| `Architecture.md`, `API-Contracts.md` | Components, data flow, service contracts |
| `Schema.md`, `DATA_STORAGE.md` | Persistence and storage contracts |
| `Phases.md` | Phase definitions and phase status |
| `OPERATOR_PACK_2026_10_15.md` | Signed operator policy, subject to clearly dated amendments |
| `REAL_MONEY_READINESS.md`, `REAL_MONEY_READINESS_CHECKLIST.md` | Readiness criteria and gate checklist |
| `Rules.md`, `THREAT_MODEL.md`, `Environment.md`, `Testing.md` | Engineering/security/config/testing controls |
| `Progress.md`, `Decisions.md`, `Bugs.md` | Delivered history, architectural decisions, known defects |
| `CONDITION_COVERAGE_2026_10_19.md`, `ROUND_CHANGES.md`, strategy exports | Dated research evidence; not a live authorization |
| `CREDENTIAL_ROTATION_AND_HISTORY_PURGE.md` | Security runbook; operator actions and secrets must not be copied into this roadmap |

Dated task plans and investigation notes are historical unless this roadmap or `Phases.md` explicitly adopts a still-open item. Never use a historical measurement as a current venue state.

## Claims that must not be collapsed

- Testnet preflight success is not live account verification, and neither is profitability.
- `execution_ready` ticks are not orders, fills, closed trades, or positive expectancy.
- A backtest on a dirty fingerprint is not clean reproducibility; a positive point estimate with an interval spanning zero is not proof of edge.
- An allowlisted symbol/mode is not enabled if its strategy is retired there.
- The risk gate's maximum leverage is not an exchange setting or an instruction to maximize leverage.
- A manual order path is not authorization for automated live orders.
