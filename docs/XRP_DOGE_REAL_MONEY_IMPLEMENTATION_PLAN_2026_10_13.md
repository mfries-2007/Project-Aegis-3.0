# XRP + DOGE real-money readiness plan

**Prepared:** 2026-10-13  
**Scope:** XRPUSD and DOGEUSD only.  
**Purpose:** shortest evidence-led route to *possible* micro-live readiness, without promising profit or bypassing safety gates. This is an implementation plan, not authorization to place orders, arm live mode, alter risk limits, or change strategy eligibility.

## Executive decision

The fastest safe route is **not** to turn on both symbols now. Clear P0 data-integrity and execution blockers first; in parallel, collect reproducible evidence for XRP SWING and DOGE SWING. Treat XRP SWING as the first *candidate* only after fresh evidence and execution-readiness pass. Admit DOGE only after resolving its same-window sign instability and the conflict between corpus walk-forward and engine results. Exclude XRP SCALP and DOGE SCALP from real capital for now: XRP SCALP is negative with fee share above 100%; DOGE SCALP's latest fee share is 44.7%, above the project's 25% cost gate. Maker re-cost estimates are not maker-fill evidence.

**No real-money activation is authorized by this plan.** Keep `LIVE_ALLOWED=False`; any pilot before the standing 80% OOS win-rate bar requires the operator to explicitly choose and document that exception. Otherwise, the strict 80% OOS gate remains mandatory. No threshold, confidence floor, or risk limit is to be relaxed to manufacture readiness.

## Evidence snapshot and limits

The latest in-repo XRP/DOGE round notes and exports are dated 2026-10-11/12; use this as a planning baseline, not a live account reading. Recheck the actual files and exchange state before each execution task.

| Cell | Latest documented result | Readiness interpretation |
|---|---|---|
| XRPUSD SWING | n=41; expectancy +1.1450; P(expectancy <= 0)=0.0718; fee share 7.0% | Best first candidate, but documented `execution_ready` throughput is still zero. Backtest evidence alone does not clear the live gate. |
| DOGEUSD SWING | n=82; expectancy +0.1099; P(expectancy <= 0)=0.1644; fee share 11.0% | Not yet reliable: the same-window export previously read -0.0592, and the 2026-10-11 engine run reported net -8.1725 while corpus walk-forward was positive. Reproduce and reconcile before any capital decision. |
| DOGEUSD SCALP | n=232; expectancy +0.0678; P(expectancy <= 0)=0.1893; fee share 44.7% | Does not pass the current fee-share ceiling. Keep out of live allowlist until actual-fee economics pass on comparable evidence. |
| XRPUSD SCALP | n=46; expectancy -0.0274; P(expectancy <= 0)=0.5310; fee share 134.6% | Fails; keep excluded. Do not use maker re-costed historical trades as proof of achieved live fees. |

The 2026-10-12 funding note also reports **zero `execution_ready` candidates** on its XRP SWING diagnostic and marks throughput as the critical path. The current Go/No-Go readiness checklist additionally lists unresolved ledger reconciliation/loss-stop feed, kill-switch drill, feed-flap guard, bracket-leg `product_id`, deadman behavior, prod product/latency verification, and a clean final-config testnet rehearsal. These statuses are documentary and may have changed; verify them rather than assume either failure or completion.

## Ordered work plan

### Gate 0 - Freeze a trustworthy baseline (read-only; first)

1. Record the current Git diff/status, hashes and timestamps for the four in-scope `data/backtests/*_latest.json` exports, strategy config, execution policy, and relevant ledgers. Preserve existing results before any round overwrites them.
2. Re-run read-only reconciliation and readiness reports; record account mode, `LIVE_ALLOWED`, armed state, kill-switch state, open positions/orders, current cell exports, and heartbeat/feed status. Do not expose or copy API secrets.
3. Resolve contradictory/stale docs against the latest export and testnet records. Mark each item **built / measured / validated** separately. Do not treat paper/demo/testnet fills as real-book evidence.

**Exit:** immutable baseline bundle and one short status sheet, with no order placement or data cleanup inferred from matching prices alone.

### Gate 1 - Close account-state and risk-control blockers (P0)

1. **Ledger identity and close-once behavior:** use position identity (`opened_at` / signal identity), not price/PnL/quantity similarity, for dedupe. Keep ambiguous historical clusters for operator adjudication. Trace and stop the documented double-close path; prove repeated close notifications count as one loss and two real same-price trades remain two trades.
2. **Make every stop operational:** wire the consecutive-loss counter to production close outcomes; prove daily drawdown, per-trade sizing, open-position/notional limits, and fail-closed feed behavior with negative tests. Verify the boot reconciliation cannot silently discard or orphan an open position.
3. **Operator-owned account cleanup:** inspect and, if still present, flatten stale testnet positions/orders using reduce-only controls. Confirm zero unintended open orders/positions afterward. This is an operator action, not an unattended bot task.
4. **Kill switch and feed flap:** drill both the GUI hotkey and file kill switch on testnet; prove new entries stop and outstanding orders are handled. Prove unhealthy/stale feed blocks new entries and recovers only after health is restored.

**Exit:** evidence-backed reconciliation; all critical risk-stop negative tests pass; no unresolved duplicate-close mechanism; no stale testnet exposure; operator can stop trading promptly. Any unresolved ledger ambiguity stays visibly excluded from performance statistics.

### Gate 2 - Finish and rehearse the XRP/DOGE order path (P0)

1. Verify live XRP and DOGE product specifications from the venue's public production endpoint: product ID, contract unit/value, lot step/minimum, tick size, fees, leverage and position limits. Compare against config and stop if any mismatch remains. Do not infer DOGE contract size from XRP.
2. Fix and test bracket-leg `product_id` propagation. Confirm venue bracket semantics with an already-open testnet position; verify stop and target are attached to the intended position, survive restart, and cannot invert/cross due to precision rounding.
3. Confirm the deadman/heartbeat endpoint and expected expiry behavior. If unsupported, document the exchange-side protection gap and require an operator-approved compensating control; do not describe an unverified endpoint as passed.
4. Capture decision-to-ack, decision-to-fill, tick-to-management, intended-vs-filled price, rejects/retries, and realized fees. Compare achieved fees to the fee model; missing measurements are **unknown**, not zero.
5. Run one controlled final-config testnet rehearsal per eligible symbol: place - verify fill/open position - bracket - manage - cancel/flatten - restart/reconcile. Include rejection tests for missing product ID, invalid size, breached caps, stale feed, kill switch, and duplicate close. Do not use live credentials/orders in this stage.

**Exit:** all rehearsal assertions pass and reconcile to venue state; no orphan orders/positions; verified fee/slippage/latency fields populated; no unbounded retry or fail-open path.

### Gate 3 - Establish stable cell evidence and actual throughput (P1; run alongside Gate 2)

1. Use identical code/config, fee assumptions, windows, and export schema across repeated XRP/DOGE runs. Archive each run with data hash, code fingerprint, mode, fees, configuration, and timestamp. Never overwrite the only baseline.
2. Diagnose the full funnel for **XRP SWING and DOGE SWING** first: candidates - valid candidate - risk/fee gates - verdict - `execution_ready` - simulated/testnet order outcome. Fix only the measured binding defect; retain confidence and risk floors. A strategy that finds no setup is not evidence to waive its gate.
3. Require at least one eligible cell to produce `execution_ready` on three separate days and a measurable steady rate before Go/No-Go. Report candidates, ready signals, fills, rejects, and closes separately; zero fills must not be labeled a strategy loss or a pass.
4. For each cell considered for trading, require its own current export, at least 30 closed trades (prefer 50+ before any scale-up), positive OOS expectancy, `P(expectancy <= 0) <= 0.20`, and the standing 80% OOS WR rule unless the operator explicitly records a micro-pilot exception. Require results to hold across at least three disjoint chronological windows; explain any fold that is underpowered.
5. Reconcile DOGE SWING's corpus signal result with engine-path results. The engine must include actual entry/exit geometry, fees, funding, lot sizing, liquidation and realistic execution assumptions. A positive corpus label or a changing `*_latest.json` alone is insufficient. If the sign flips across comparable runs, classify the edge as unstable and block DOGE.
6. Keep DOGE SCALP and XRP SCALP out of the candidate allowlist until they independently pass both statistical and fee gates. A modeled maker re-cost can prioritize a later experiment, but only naturally accrued, resolved maker rests can prove maker fills/fees; do not place extra orders solely to manufacture a sample.

**Exit:** reproducible per-cell evidence, positive expectancy after all costs, thresholds met, and one strategy/cell can produce ready signals on multiple days. If a cell fails, it stays excluded; do not optimize against the holdout or lower the bar.

### Gate 4 - Paper/testnet endurance, observability, and release quality (P1)

1. Run the final XRP/DOGE eligible configuration in paper/testnet with strict symbol allowlisting, at most one open position across the two correlated assets, limit-order-only policy where supported, and the smallest venue-valid size. Keep daily-loss, consecutive-loss, trade-count, notional and session stops enforced.
2. Observe through the measured high-confidence trading hours. Close the overnight coverage gap only through reviewed, operator-approved scheduler changes; verify the watchdog, uptime task, battery behavior, stale-heartbeat restart and stop window in operation.
3. Reconcile every decision/order/fill/bracket/close across app journal, local trade store, and venue/testnet. Alert on stale heartbeat, unknown balance, missing venue order count, unpriced fill, unexpected fee, orphan exposure, quarantined row, and unexplained ledger mismatch.
4. Add the highest-value headless tests for decision payload and `TerminalStateService` mapping, plus lint/type/coverage gates as a separate quality task. At minimum run targeted tests, full offline suite, syntax verifier, diff checks, and a packaged-app smoke test on the final candidate build. Confirm tests do not mutate production ledgers.

**Exit:** a sustained clean rehearsal with complete, reconcilable records and no unresolved safety warnings. Duration is determined by enough independent trades and market regimes, not a calendar promise.

### Gate 5 - Written Go/No-Go and tightly capped micro-live (operator decision only)

Before any real order, the operator reviews and signs a pack containing: exact allowed cell(s), verified venue specs, seed amount, maximum lots/notional, one-position cap, per-trade and daily loss caps, consecutive-loss halt, session trade cap, order/exit policy, fee/slippage assumptions, uptime plan, kill-switch procedure, evidence and known limitations. Confirm API key permissions/IP allowlist privately; never put credentials in the document.

There are two policy paths because project docs differ on whether a micro-pilot may precede the 80% OOS gate:

- **Strict path (default):** no real orders until the standing 80% OOS WR, sample, positive expectancy, fee, safety, and execution gates all pass.
- **Early micro-pilot exception:** only if the operator explicitly records that deviation at Go/No-Go. Start with one symbol and one eligible cell, manual confirmation for every order, one venue-minimum lot (or lower risk-valid size), one open position total, and the smallest explicitly approved seed. This is a controlled risk experiment, **not** readiness proof and not a promise of profit. Keep the other symbol disabled until the first has clean reconciled outcomes and a separate approval.

In either path: `LIVE_ALLOWED` remains false until the actual signed decision. Do not turn on unattended live automation as part of the pilot unless separately approved after manual-confirm operation is proven. A failed guard, unknown exposure, stale feed, ledger mismatch, or loss limit stops entries and requires human review.

### Gate 6 - Advance or stop; never auto-compound

Run micro-live for at least the planned 2-4 weeks **and** enough trades to compare like-for-like with paper. Advance only after the approved cell's realized net expectancy/fees/slippage reconcile, results stay within the pre-agreed paper tolerance (existing plan: win rate within +/- 5 percentage points), and there are no risk-limit or reconciliation breaches. Low sample, mixed results, or missing telemetry means extend or stop, not scale. Half-scale and full-scale require separate written reviews. Profit is not automatically added to approved capital; the operator must explicitly approve any increase.

## Work ownership and safe parallelism

These are separable task cards; no work sessions or live actions are started by this plan.

| Workstream | Owner | Scope | Depends on |
|---|---|---|---|
| A - ledger and risk stops | implementation agent + operator for ambiguous historical rows/testnet cleanup | close-once identity, outcome feed, loss/drawdown tests, kill switch, feed fail-closed | Baseline Gate 0; no strategy changes in this stream |
| B - venue contract and rehearsal | execution agent; operator approves any scheduler/account actions | XRP/DOGE spec verification, bracket/deadman, telemetry, final testnet rehearsal | Baseline Gate 0; coordinate code files with A using source locks |
| C - cell evidence and funnel | research agent | preserve runs, aligned multi-window exports, XRP/DOGE funnel, engine/corpus reconciliation, cell-by-cell allowlist recommendation | Baseline Gate 0; uses engine lock and does not alter live execution policy |
| D - final review | operator + all owners | reconcile gates, choose strict vs explicitly documented pilot exception, sign exact caps/allowlist | A-C exit criteria |

Only independent tasks should run concurrently. Backtests remain serialized by the engine lock; edits use `core.source_lock.edit_lock`; no broad staging or commits. Do not edit generated/account ledgers to make reports agree.

## Stop conditions

Stop the path and return to paper/testnet if: DOGE evidence remains contradictory; a cell's sign is unstable; fee share exceeds the approved ceiling; product/contract specs are unknown; bracket/deadman behavior is unverified; any live path can bypass risk gates; orders cannot reconcile to venue state; a kill-switch drill fails; test runs mutate production state; or operator approval is absent.

**Definition of success:** a small, auditable, operator-controlled experiment whose losses are bounded and whose evidence can disprove the edge. Reaching the funding target or making a profit is not guaranteed and is not itself evidence of readiness.
