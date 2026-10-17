# Real-money autopilot readiness — every remaining item, priority order

**Written 2026-10-12.** Scope: getting AEGIS to placed real orders on
Delta, XRP + DOGE only, with `LIVE_ALLOWED` still `False` until the
operator's own Go/No-Go.

**The date.** Earliest honest first real-money session: **2026-10-27**,
the day after a passed Go/No-Go review on **2026-10-26** — which is the
date the operator's own `docs/GO_LIVE_2026_10_31.md` already names.
Hard preconditions on that date holding are in **P1**; if they do not
hold at the 10-26 review, the honest date moves to the **2026-11-07**
re-review (Step E in `docs/Phases.md`), not later by drift.

Tiers are ordered by "how much does this block a live order", and within
a tier from smallest job to biggest. **P0 items each block everything
below them** — they are the ones that turn a good strategy into a lost
account.

---

## P0 — Safety and truth. Nothing below matters until these are done.

| # | Item | State today | How it is verified |
|---|---|---|---|
| 0.1 | **Ledger integrity: duplicate rows** | 🟡 **CAUSE FIXED 2026-10-13; one historical cluster needs an operator call.** The "dedupe on `(symbol, entry, stop, pnl)`" rule in this row is **wrong — do not apply it** (see the correction below). What was actually wrong was a **live** defect: `TradeLogger` snapshotted the written signal ids **at construction**, so its guard only ever held within one logger instance and could not see another process's append. Measured: `XRPUSD-BUY-79dc898b910c` was journaled **twice**, identical money fields, `closed_at` 08:21:38 vs 08:37:05, `regime` RANGING vs TRENDING_BEAR. Fixed in `storage/trade_logger.py` (mtime+size-keyed refresh, consulted at save time) and covered by `tests/test_trade_logger_dedupe.py` (6) + `tests/test_dedupe_trade_ledger.py` (6). The residue row was quarantined by `tools/dedupe_trade_ledger.py` (feed 49 → 48, idempotent). Reconciliation verdict moved from *"1 signal id closed more than once"* to **0**. | Re-run `python -m tools.dedupe_trade_ledger` (no-op when clean) and the store-side `dedupe_recloses`; the five store clusters stay flagged |
| 0.2 | **Ledger integrity: phantom/unit-mismatched rows** | ⚠️ **unchanged — historical and NOT auto-decidable.** `data/aegis.db` still holds `pnl −248.87` (BTCUSD) and `+731.04` (XRPUSD) on a sub-$5 account, the same trades also booked at −2.88 / +5.89. **Every one of these rows has `opened_at IS NULL`** and they all predate 2026-10-07, so there is no identity to test and no safe rule that can separate "one trade recorded twice" from "two real trades that happen to share prices". Measured: 59 of 70 closed rows have `opened_at` NULL, **all of them written 2026-08-19 → 2026-10-06**; every row written since 2026-10-07 carries it. **The forward path is therefore already sound — this is a historical-cleanup decision, not a code defect.** | Operator decides the 5 store clusters individually. Do **not** key on prices: ids 130/131 agree on entry, exit, quantity **and pnl** with `opened_at` 8s apart — two real trades, and a price/amount rule would erase a real loss |
| 0.3 | **The 3-loss stop must count real trades** | ✅ **WIRED AND DRILLED 2026-10-13 — the stop previously could not fire at all.** It was marked "tested" for months and that was the wrong claim: the counter was correct, and **nothing fed it**. `AutopilotRun.note_trade()` had no production caller, and `DemoTradingService._poll_recorder()` called `demo_recorder.poll()` and **discarded the return value** — every close was detected and then dropped. A run could take three losses in a row and never halt. Separately, the recorder was polled *inside* `tick()`, which only runs on an `execution_ready` pair, so the streak could only advance on cycles that also placed an order. Fixed with `note_close()` (split from `note_trade()` so the close does not double-charge the trade budget `_scan_pair` already spends), `DemoTradingService.take_closed_trades()` / `poll_recorder_once()`, and a per-cycle poll in `cycle()` placed **before** `check_halt()`. Identity is `(symbol, side, opened_at)`, the same rule as 0.1. Drill: `tests/test_autopilot_outcome_feed.py` (22). | Keep the drill in CI. `test_three_deliveries_of_one_close_do_not_halt` is the control that must never be deleted |
| 0.4 | **Daily drawdown cap (`0.10`)** | ✅ **already live — 0.3's fix also repaired this half.** `check_halt()` reads the live balance, so this stop always worked; it was the consecutive-loss half beside it that was inert. It now also has its day baseline set from the first close of the day (`note_close`), which it never was before. Covered by `test_daily_drawdown_halt`, `test_drawdown_within_limit_does_not_halt`, `test_halt_is_sticky_once_set` and the `TestDayBaseline` group | **Baseline survives a restart — DONE.** The streak and day baseline now persist through `execution/risk_state_store.py` (`save`/`restore`, wired in `tools/demo_autopilot.py`). Proven by `tests/test_autopilot_risk_persistence.py`: `test_a_restart_does_not_hand_the_run_three_fresh_lives` (loss, loss, RESTART, loss → halt) and `test_the_day_baseline_survives_a_restart`. The old "(streak is in-memory)" note no longer applies. |
| 0.5 | **Kill switch** | ✅ **DRILLED END TO END 2026-10-16 — and the venue half found two real defects, both fixed.** File path drilled both ways — present ⇒ the real gate refuses on the *kill-switch* branch; deleted ⇒ the refusal moves to the *arm* branch, proving the file is what blocks. The GUI `Ctrl+Alt+K` slot fired offscreen wrote the file and flipped the toolbar to `KILLED`. The cancel-all sweep reached **6/6** mapped products against a recording fake and reports a refused cancel (`FAILED 1: ...`) instead of hiding it. Audited: `data/execution/audit.jsonl` rows `BLOCKED_KILL_SWITCH` / `BLOCKED_NOT_ARMED`, component `drill_p05`. File now **absent**, released by hand (no code in the tree may delete it). **Venue half now run:** a real resting XRPUSD order was placed, then cancelled by the standing sweep (`cancelled 1/1 still-open order(s) by id; venue now reports 0 open`) and again through the real `Ctrl+Alt+K` shortcut; a fresh armed process still refuses new entries from the file alone. First attempt **failed** and exposed two defects — the sweep was blocked by the file the engage path had just written, and `cancel_all(symbol)` cancels nothing on the venue (`DELETE /v2/orders/all` answers success) — both fixed with tests. See `docs/KILL_SWITCH_DRILL_2026_10_16.md` | Venue reads: 0 open orders, 0 open positions. Tests: `test_kill_switch_lets_cancels_through_and_nothing_else`, `test_the_sweep_finishes_by_cancelling_what_is_still_open_by_id`. The operator still signs the row |
| 0.6 | **Stale testnet legs** | ✅ **FLATTENED AND VERIFIED 2026-10-16 — and the count was wrong: the venue held 3 legs, not 6.** `/v2/positions/margined` returned ETHUSD 1 lot, XRPUSD 1 lot, PAXGUSD 1 lot. All three closed reduce-only (`AEGIS-CLOSE` `…942` / `…943` / `…945`) and the venue then returned `result: []`. Two defects blocked it first: the risk gate refused **every** close (the exposure caps read the current book, so an over-cap account could not be reduced — fixed in `risk/risk_engine.py` with `reduce_only` skipping the growth caps), and the close path sent the **wrong side** (it guessed from `/v2/fills?product_id=…`, which returned the same rows for three products; it now uses the sign of `size`, which is all the venue reports) | Venue read after: 0 open legs, 0 open orders. `tools/_p0_flatten.py` now refuses to print BOOK FLAT without a fresh venue read. **Re-read minutes later the book was no longer flat** — the running demo automation had opened a fresh XRPUSD short (`demo_trades.jsonl` ENTRY `2026-10-16T16:57:17Z`, order `2175544179`). The flatten is verified; a 24/7 demo loop is what stops it staying that way, so stop the loops for a go-live flatten |
| 0.7 | **Feed-flap guard** | ✅ **BUILT, WIRED, ROOT CAUSE FOUND AND FIXED (2026-10-14).** *Part 1 — the guard.* Outages were logged and never acted on. Measured on the 1m candles `CandleService.load()` returns — the exact rows `_scan_pair` analyses: BTCUSD/ETHUSD/DOGEUSD/PAXGUSD **~4520 min (3d) old**, SOLUSD ~3498 min, XRPUSD ~2 min. **No entries had been placed on those bars** (700 run rows, 0 entered), so nothing was lost — it was one `ready` away. New `execution/feed_health.py`, consulted **before** `analyze()`. Four rules, all failing closed: `feed_in_outage`, `feed_recovering` (3 consecutive successes), `feed_flapping` (3 outages / 30 min), `feed_stale`. 30 tests. *Part 2 — why the data was stale.* Structural: `always_on_scanner.FOCUS_SYMBOLS` defaults to **`"XRPUSD"`**, and that scanner rotation is the **only continuously-running caller of `CandleService.history()`** — the only thing that fetches *and* persists candles. `tools/backfill_candles.py` covered the full roster but was manual and unscheduled. So focusing the money silently stopped collecting the data. *Part 3 — collection restored.* `AEGIS_CandleBackfill` scheduled **hourly** (`backtest_output/candle_backfill_hidden.vbs` → `candle_backfill.bat`, same pattern as `uptime_hidden.vbs`); verified end-to-end through Task Scheduler. ~35k bars restored, 100% coverage on 1m/5m/15m for all six. | **Two silent-failure modes found while scheduling it, both fixed.** `CandleService.save()` gave up on the first write-lock loss and its caller could not recover — with `xrp_nightly_sweep` holding the lock, 15 of 18 pairs lost their whole batch. Now retried (3 attempts, backoff, **only** for "locked" — disk-full and a malformed row are not transient). And `backfill_candles` printed the **in-memory** merge count as though it had landed (`merged: +102 new candles (23962 -> 23962)`); it now reports INTENDED vs **LANDED**, measured by reading the archive back. `CANDLE_MAX_AGE_SECONDS` raised 3600 → 7200 to match the hourly cadence — a health check red by default is one operators learn to ignore. 1h candles stopped 2026-10-04 and 1d has never had a row for any symbol; both outside the decision path, still flagged. *Part 4 — the cadence mismatch, **DECIDED AND FIXED 2026-10-15**.* Part 3 restored an HOURLY collection job, and the entry guard was already demanding bars no older than 300 s. Those disagree, and the measured consequence was that an allowlisted symbol whose archive only the hourly job refreshed was tradeable for about five minutes in sixty and refused for the other fifty-five (DOGEUSD 1613 s on 2026-10-15 — an ALLOWLISTED symbol, in the refused state). **Decided: the guard keeps its 300 s and the COLLECTION moves.** Widening the guard was refused on purpose — it accepts an hour-old price as the basis for a new live order, which is the shape of the incident this guard exists for, and it makes the verdict depend on a number chosen to match a scheduler. New `market_data/feed_collection.py` fetches a roster symbol exactly when the **guard's own `max_stale_seconds`** says the archive is behind it, and `tools/demo_autopilot.py` serves those bars to the guard. The budget is READ FROM THE GUARD rather than restated, so the two cannot drift again. 23 tests in `tests/test_feed_collection.py`, including the acceptance case (the 1613 s DOGEUSD row must come out tradeable) and the fail-closed case (a failed fetch leaves `feed_stale` intact); `DEFAULT_MAX_STALE_SECONDS == 300` is pinned there, so widening the guard now fails a test |
| 0.8 | **Three-key live activation** | ✅ **Confirmed 2026-10-15 — the property is asserted, not assumed.** Keys as implemented: `LIVE_ALLOWED=True`, `AEGIS_LIVE_CONFIRM=I_UNDERSTAND`, `AEGIS_EXEC_ARMED=1` + an in-process `arm()` call; none is present and `LIVE_ALLOWED=False` is correct. The earlier "an operator config file" wording named a file never built — deliberately, as a durable *enable* artifact has the wrong fail-safe polarity. The durable record is `data/execution/audit.jsonl` plus the written pack (`docs/OPERATOR_PACK_2026_10_15.md` §A) | `tests/test_execution_safety.py::test_live_order_blocked_with_any_one_key_missing` — passes, incl. a positive control (all three present ⇒ allowed) |

## Gate 3 — throughput: `execution_ready` = 0. MEASURED 2026-10-14, no threshold touched.

`tools/execution_ready_diagnosis` over XRPUSD SWING, 725 ticks:

| stage | count | share |
|---|---|---|
| **no_valid_candidate** | **725** | **100.0%** |
| verdict_not_grade | 0 | 0.0% |
| confirmations_incomplete | 0 | 0.0% |
| liquidation_veto | 0 | 0.0% |
| execution_ready | 0 | 0.0% |

**Every tick dies at the first gate.** Nothing downstream — verdict
grading, confirmations, the liquidation veto — is even reached. Verdict
distribution across all ticks: 716 `NO TRADE`, 9 `WATCH`, 0 `EXECUTE` /
`GOOD` / `HIGH CONVICTION`. On the wider window `valid_gate_diagnosis`
reports 114 of 2901 strategy evaluations surviving (**3.9%**).

Refusal reasons over 200 sampled ticks, most frequent first:

| refusals / 200 | reason | clears by |
|---|---|---|
| 200 | **Higher TF not aligned** | market / strategy change |
| 200 | **Small account balance** | operator raising `data/active_wallet.json` |
| 183 | Poor Risk Reward | market / strategy change |
| 182 | No valid strategy | market / strategy change |
| 182 | Risk Reward below 2 | market / strategy change |
| 142 | Weak Volume | market |

The strategy layer is **working**: the top reasons are a breakout
strategy refusing to trade mid-channel (866 "Inside the Donchian channel"
on the wider window), an order block refusing once mitigated (492), and
an ATR dead-zone filter. These are the strategies behaving correctly on
a quiet tape, not a defect.

### THE TRAP — `--balance` on the diagnosis tools is cosmetic

`tools/execution_ready_diagnosis` and `tools/valid_gate_diagnosis` both
accept `--balance` and both pass it to `analyze()`. It changes nothing on
the live path:

    passed     0.40 -> effective 0.4
    passed    99.00 -> effective 0.4
    passed  1000.00 -> effective 0.4
    passed 50000.00 -> effective 0.4

`AnalysisService.analyze()` clips to
`active_wallet_service.effective_balance(balance)` — "whatever a caller
passes, the engine cannot size beyond the amount the operator approved"
(`data/active_wallet.json`: `amount: 0.4`, label `APPROVED TO TRADE`).
**The rail is absolute and correct.** Do not read "identical results at
$0.40 and $99" as "capital is not the constraint" — it is the opposite,
and it cost two wrong conclusions here before the rail was found.

### What this means for the remedy

Funding the account clears **one** of the top two refusals
(`Small account balance`) and **none** of the other four, which are
strategy-quality refusals on this window. So Gate 3 throughput cannot be
bought with money alone, and it must **not** be bought by lowering the
confidence floor: `valid_gate_diagnosis` shows 7 momentum signals missing
the floor by a median of 5 points, and closing that gap is exactly the
threshold-tuning this project has ruled out.

---

## P1.3 — `_cell_export_positive()` enforced a weaker bar than the one written above it (FIXED 2026-10-14)

The `MEASURED_POSITIVE_CELLS` comment states the operator's own bar as
**`P(exp <= 0) <= 0.20`, `n >= 30`**. The function read **`expectancy > 0`**
and nothing else, so the comment described a gate that was not the one
running.

Measured 2026-10-14, every roster cell against both bars:

| Cell | n | expectancy | P(exp≤0) | in allowlist | code said | bar says |
|---|---|---|---|---|---|---|
| ETHUSD/SWING | **19** | +0.1693 | 0.3198 | no | ADMIT | refuse |
| SOLUSD/SCALP | 106 | +0.0887 | 0.3195 | no | ADMIT | refuse |
| **DOGEUSD/SWING** | 82 | +0.0721 | **0.2466** | **yes** | **ADMIT** | **refuse** |

Only the third was **reachable** — `symbol_allowed()` consults the
allowlist before the export, so the other two never had an export verdict
read. The live exposure was DOGEUSD/SWING, trading on an export carrying
a **62% chance the edge is negative or zero**.

**Fixed.** Both thresholds are now named constants
(`CELL_MAX_P_EXPECTANCY_LEQ_ZERO = 0.20`, `CELL_MIN_TRADES = 30`) read on
every run. Two consequences, both deliberate:

- The old docstring waived the sample floor citing **ETHUSD SWING at
  n=19** as an exception "the operator kept knowingly". That cell left the
  allowlist, so the waiver's stated authority is gone. All three surviving
  cells clear n≥30 (232 / 82 / 41), so it costs nothing today.
- An export with an expectancy but **no `P` measure** now reads UNKNOWN
  and refuses, where before it was admitted on the point estimate alone.
  That is stricter than before and is the point: a gate that cannot
  measure confidence has no business admitting.

**Nothing here widens what can trade.** `MEASURED_POSITIVE_CELLS` stays
the explicit per-cell decision surface; this function only refuses. 30
tests in `tests/test_cell_export_bar.py`.

Do **not** dedupe on `(symbol, entry, stop, pnl)`, and do not add `pnl`
or `quantity` to it. That was tried on 2026-10-10 and on 2026-10-12, and
both times it was unsafe:

* 2026-10-12, the store-side attempt keyed on
  `(symbol, side, entry, exit_price)` and **deleted 9 rows**. Only 1 was
  justified; the other 8 were restored from
  `data/aegis.db.bak_20261012_223614`. See `tests/test_trades_store_dedupe.py`.
* 2026-10-13, re-checked as part of this gate: adding `quantity` and
  `pnl` **still does not make it safe**. Store ids 130/131 agree on
  entry, exit, quantity (2.0) and pnl (−0.01798211) exactly, and are
  still **two real trades** — `opened_at` eight seconds apart, two
  distinct signal ids. Two same-sized positions that closed at the same
  price produce the same P&L by construction, so amount equality is not
  identity either.

**Identity is the position's open instant** (`opened_at`), or the entry
decision (`signal_id` on the ledger side). A price or amount collision
is reported, never deleted. Where `opened_at` is NULL there is no
identity to test, so the cluster is a finding for a human.

Two consequences worth keeping: a same-price cluster under different
signal ids is **not** a defect — the reconciler now reports
`1 ledger group(s) share prices across signal ids` for two genuinely
separate XRPUSD decisions, which is the correct outcome. And the fix
that mattered was not a rule at all: it was making the existing rule
**run at the right time** (`storage/trade_logger.py` consulted the file
at save time instead of trusting a construction snapshot).

## P1 — The evidence gates for the Go/No-Go decision

| # | Item | State today | Threshold |
|---|---|---|---|
| 1.1 | **M2 — execution_ready throughput** (the critical path) | ❌ **0** on a 100-tick XRP SWING walk; 100% `no_valid_candidate`, driven by 85% `strategy_no_setup` | ≥1 cell producing `execution_ready` on **≥3 separate days** |
| 1.2 | **M1 — cell validity** | ✅ 3 of 4 in-scope cells pass (`XRPUSD SWING` 0.0718, `DOGEUSD SWING` 0.1644, `DOGEUSD SCALP` 0.1893); ❌ `XRPUSD SCALP` −0.0274 | `P(exp ≤ 0) ≤ 0.20`, `n ≥ 30`, per cell's own export |
| 1.3 | **`_cell_export_positive()` is looser than the stated bar** | ⚠️ it tests only `expectancy > 0`, ignoring `P(exp ≤ 0)` entirely | Decide: adopt `P(exp ≤ 0) ≤ 0.20` in the gate itself |
| 1.4 | **Learning rows** | ⚠️ recorded 91/200 at last audit | 200+ before the scorecard means anything |
| 1.5 | **Trainer ship gate** | ❌ KEEP — OOS AUC 0.426 < 0.55 | Do not ship the model; the gates must stand without it |
| 1.6 | **Evidence cells at bar (n≥50)** | ❌ 0 / 40 | 40 before any scale-up beyond micro-live |
| 1.7 | **XRP SWING entry frequency** | ❌ the actual blocker behind 1.1 — three strategies legitimately find no setup on this tape | Either accept a low-frequency cell, or add a strategy with its own walk-forward |

## P2 — Engineering items the live path depends on

| # | Item | State | Note |
|---|---|---|---|
| 2.1 | **Bracket leg schema (`product_id`)** | ⚠️ propagation **done** 2026-10-17: both TP/SL legs now carry the entry's `product_id` (`test_bracket_legs_carry_the_entry_product_id`, ETHUSD so a hardcoded id fails); venue acceptance still **unverified** | `tools/probe_bracket_flow.py` now offers the flat-leg and leg-product_id shapes; the P2.7 rehearsal settles which the venue takes. The 2026-09-18 confirmation was against flat legs, so this is additive |
| 2.2 | **Acceptance-defined liquidation ceiling** | ⏳ **requested, design settled** — `safe_leverage_for_stop()` is the algebraic supremum and `check_entry()` refuses it at the boundary by ~26 ULP; today the clamp masks it with a step-down loop | One predicate used by both, so they cannot disagree |
| 2.3 | **Order Block regime-conformance A/B** | ⏳ **requested, queued** — needs one engine run; the engine is saturated | Answers whether the ban costs P&L or protects it |
| 2.4 | **Maker entry decision** | ⚠️ measured 2026-10-12, **verdict mixed** — DOGE SCALP clears its breakeven rate (`is a RESCUE: True`), XRP SCALP flips positive but does **not** clear breakeven | A live order-path change; operator's call, not a config edit |
| 2.5 | **Deadman endpoint** | ❌ unchecked | Check it, or document the exchange-side gap in writing |
| 2.6 | **Prod product-ID fetch + latency probe** | ✅ **done** 2026-10-17, read-only, staged not enabled | `tools/venue_probe.py`: production lists 1,076 products and **all six roster ids match the static map**; testnet lists 633 and matches. RTT on `/v2/products?page_size=1`: prod median 50.0 ms (n=5, p95 67.6), testnet median 48.7 ms (p95 64.4) — one earlier testnet sample spiked to 518 ms, so it is a distribution, not a constant |
| 2.7 | **Full testnet rehearsal on final config** | ❌ | place → bracket on open → manage → cancel, plus the negative tests in P0 |
| 2.8 | **Round-results → ledger reconciliation** | ❌ | Every session's closed trades must reconcile to the store and the exchange, or P0 recurs silently |

## P3 — Governance and operations

| # | Item | State |
|---|---|---|
| 3.1 | **Operator pack in writing**: seed USD, allowlist, caps, stop rules | ❌ not written |
| 3.2 | **Go/No-Go review + signature** (approve live before the 80% WR gate; automation vs manual-confirm; seed amount) | ❌ scheduled 2026-10-26 |
| 3.3 | **Kill-switch drill + 3-loss stop + daily-cap, all audited** | ❌ |
| 3.4 | **Both demo loops up 24/7** (uptime is the #1 accrual lever) | ⚠️ running |
| 3.5 | **Daily rhythm**: morning safety state + funnel counts; evening closes/hour, candidates/hour, order review | ⚠️ informal |

---

## What deliberately is NOT on this list

- Lowering the 80% WR threshold, the confidence floors, or
  `--require-positive` to manufacture trades.
- Going live before the Go/No-Go because a date is emotionally
  satisfying. A date is not evidence.
- Enabling live automation without the operator's written approval.

## The one-sentence summary

**The strategies are in better shape than the bookkeeping.** Three of
four in-scope cells pass the bar and DOGE was unblocked today; but the
ledger still contains duplicated and phantom fills, the kill switch has
not been drilled, six stale legs are open, and `execution_ready` is
still zero — so the binding constraint on real money right now is
**P0 plus M2**, not signal quality.
