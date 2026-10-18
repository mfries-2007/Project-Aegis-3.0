# XRP + DOGE funding push — plan and change log

**Goal:** grow the account from its current sub-$5 balance to the
**$20.00** target in `data/funding_goal.json` ("Collecting Principal
Amount"), on the **demo/testnet path**, then hand the operator a
decision to start real-money farming.

**Scope:** `XRPUSD` and `DOGEUSD` ONLY. Every other symbol is set aside
for the duration of this push — its legs are not run, its cells are not
traded, and its evidence is not chased. This file is the running record
of every change made to the two in-scope symbols, deliberately written
so the same method can be applied to the other four later.

---

## 1. The mark (when we are "satisfied enough")

Derived from the operator's own `docs/GO_LIVE_2026_10_31.md`, not
invented here. All four must hold:

| # | Mark | Threshold | Today |
|---|---|---|---|
| **M1** | Cell validity | each traded cell measured positive on its CURRENT export, `P(exp ≤ 0) ≤ 0.20`, `n ≥ 30` | XRP SWING ✅ · DOGE SWING ✅ · DOGE SCALP ✅ · XRP SCALP ❌ |
| **M2** | Throughput (Go/No-Go #1) | ≥1 cell producing `execution_ready` on ≥3 separate days; ≥1 ready candidate/hour | **0 — the critical path** |
| **M3** | Funding | balance reaches **$20.00** on the demo path with the caps intact (5 trades/day, 0.10 daily drawdown, 3-loss stop) | not started |
| **M4** | Safety (invariant, never traded away) | no confidence floor lowered, no risk gate relaxed, `LIVE_ALLOWED` stays `False` until the operator's explicit go | holds |

`M1` is the gate on *which* cells may trade; `M2` is the gate on
whether the engine can trade them at all; `M3` is the money. `M2`
blocks everything downstream of it, which is why it is the critical
path and why every iteration below is judged first on whether it moved
`M2`.

**What "real money" means here:** `M1–M3` do not authorise anything.
`LIVE_ALLOWED` is flipped only by the operator, explicitly. Nothing in
this file changes that.

---

## 2. The iteration protocol

The operator's instruction, made mechanical. Exactly one pass is:

1. **Find the failing thing.** Measure which gate actually consumes the
   cell — not which gate is suspicious.
2. **Change that thing**, and only that thing, under the write lock.
3. **Re-run** the affected leg (engine lock, one engine at a time).
4. **Compare** the new export against the previous one on
   expectancy / `P(exp ≤ 0)` / `n` / fee share.
5. **Keep or revert.** A change that does not move its target metric is
   reverted, not carried as "probably fine".
6. **Log it** in §4, with the before and after numbers.

Guardrail the protocol may never cross: the fix is always to change the
thing that is failing, never to lower the bar that judges it. If a cell
cannot reach its threshold honestly, it stays out of the roster.

---

## 3. Baseline (2026-10-12, fresh round exports)

| cell | expectancy | P(exp ≤ 0) | n | fee share | in `MEASURED_POSITIVE_CELLS` |
|---|---|---|---|---|---|
| XRPUSD SWING | **+1.1450** | 0.0718 | 41 | 7.0% | yes |
| XRPUSD SCALP | **−0.0274** | 0.5310 | 46 | 134.6% | no (retired) |
| DOGEUSD SWING | **+0.1099** | 0.1644 | 82 | 11.0% | **no — stale retirement** |
| DOGEUSD SCALP | **+0.0678** | 0.1893 | 232 | 44.7% | **no — never admitted** |

Binding gate per cell, measured:

- **XRP SWING** — the only cell that is both positive and admitted. Its
  failing thing is **frequency**: the strategy layer yields
  `no_valid_candidate` on 100% of a 100-tick archive walk (85%
  `strategy_no_setup`), so 0 `execution_ready`. Not a bug — three
  enabled strategies correctly declining — but it is what M2 measures.
- **XRP SCALP** — the failing thing is **economics**: fee share 134.6%
  of the move. It trades a cost wall it cannot clear.
- **DOGE SWING** — the failing thing is the **allowlist**. It was
  retired on 2026-10-11 when its export read −0.0592; re-running the
  same window twice since has read −0.0592 → +0.1099, and the CURRENT
  export passes M1 with n=82. Policy, not strategy, is blocking it.
- **DOGE SCALP** — the failing thing is the **allowlist**. Never
  admitted to the set despite passing M1 with the largest sample of the
  four (n=232).

**The one-line diagnosis: XRP is blocked by the market, XRP SCALP by
fees, and DOGE by our own allowlist.**

---

## 4. Change log

Each row is one iteration of §2. "Target" is the metric the change was
supposed to move.

| # | Date | Symbol / cell | The failing thing | Change made | Target metric | Before → After | Kept? |
|---|---|---|---|---|---|---|---|
| 1 | 2026-10-12 | DOGEUSD SWING + SCALP | allowlist (`MEASURED_POSITIVE_CELLS`) refused both although their own exports pass M1 | both cells admitted to the set; `FUNDING_GOAL_SYMBOLS` scope added; pinning tests updated | DOGE tradeable at all | 0 admitted DOGE cells → **2** | **KEPT ✅** |
| 2 | 2026-10-12 | XRPUSD SCALP + DOGEUSD SCALP | the cost wall: fee share 134.6% (XRP) / 44.7% (DOGE) of the captured move | **not a re-run** — the managed exit was already A/B'd and LOST (see below), so the cost itself was attacked: maker-entry re-cost via `tools/maker_recost.py` | fee share ↓, expectancy > 0 | XRP SCALP exp **−0.02629 → +0.12708**, fee share **134.61% → −67.31%**, gate FAIL → **PASS**; DOGE SCALP exp **0.06773 → 0.14981**, fee share **44.68% → −22.34%** | **measured, not yet acted on** ⚠️ |
| 3 | 2026-10-12 | XRPUSD SCALP (Donchian Breakout) · DOGEUSD SCALP (ADX Pullback) | the per-strategy split: one strategy appeared to carry the cell's entire loss | retire that strategy **mode-scoped** in `config/strategy_config.py` | cell net > 0 at **taker** | XRP SCALP re-run: Order Block alone **36 trades, WR 27.78%, PF 0.8689, net −8.3321**, `P(exp ≤ 0) = 0.6598` — the cell got **WORSE** (−1.26 → −8.33) | ❌ **FAILED → REVERTED** |

### Iterations ruled out before spending a run

The protocol's own discipline: measure the failing thing, then check
whether the change has ALREADY been measured. Three were discarded this
way, each *without* burning an engine run:

- **The managed exit model for XRP SCALP.** The obvious fix for a
  134.6% fee share. `docs/current_task.md` records it was already
  A/B'd on 2026-10-10 and **loses on both legs** — SWING net +46.48 →
  +8.34 (PF 1.8133 → 1.1785), SCALP +1.99 → **−27.70** (PF 1.0256 →
  0.5504), fee share 90% → **368%**. Three parameter sets, verdict
  stands. The fee floor fixed the per-trade pathology but the widened
  trail gave back more than it saved. **Ruled out — it makes the
  failing metric worse, not better.**
- **Lowering the XRP confidence floor** to raise entry frequency. The
  operator's own forbidden move (`"Those are how this account dies"`),
  and not even the binding gate: on the walk the floor rejected **0**
  of the signals that reached it.
- **Waiving Order Block's regime-conformance ban.** Measured: Order
  Block is rank #1 of 3 on XRP SWING *with the ban active*, so the gate
  is not what is costing it. Trading the un-gated setups would spend
  real risk on a subset the backtest never validated.

### Iteration 2's real finding: the drag is ONE strategy, not the cell

Re-costing as maker (read-only, no engine run) turned XRP SCALP's gate
from FAIL to PASS and cut DOGE SCALP's fees below zero, but the
per-strategy table underneath is the more useful result:

| cell | strategy | n | net @ taker | exp @ taker |
|---|---|---|---|---|
| XRPUSD SCALP | Order Block | 36 | **+2.4786** | +0.0688 |
| XRPUSD SCALP | Donchian Breakout | 10 | **−3.6879** | −0.3688 |
| DOGEUSD SCALP | Donchian Breakout | 147 | +20.7966 | +0.1415 |
| DOGEUSD SCALP | FVG | 7 | +2.4666 | +0.3524 |
| DOGEUSD SCALP | ADX Pullback | 75 | **−7.1058** | −0.0947 |
| DOGEUSD SCALP | Squeeze Breakout | 3 | −0.4430 | −0.1477 |

**XRP SCALP is negative at taker *only* because of Donchian Breakout** —
Order Block is positive at taker on the very same window. And DOGE
SCALP's one drag is ADX Pullback, on a non-thin n=75. A cell that looks
like a failing cell is often a good strategy plus a bad one, and the
fix is a roster change, not a strategy rewrite.

Caveat recorded honestly: XRP's Donchian-on-SCALP sample is **n=10**,
which is thin. That is precisely why iteration 3 is confirmed by a
re-run rather than by this table.

⚠️ **Iteration 2 is measured but deliberately NOT acted on yet.** A
maker entry is a *live order-path* change (rest the entry, cancel and
cross if unfilled), not a config change, and the tool's own verdict is
mixed: net expectancy flips positive, but `maker clears breakeven`
reads **False** for XRP SCALP (the blended 0.000236 entry rate still
sits above the 0.000175 breakeven rate). For DOGE SCALP it reads
**True** and the tool flags `is a RESCUE: True`. So the XRP flip rests
on the existing trades' gross, not on the cost being genuinely cleared,
and it needs the operator's decision before it becomes an order path.

---

## 5. Notes for extending this to the other four symbols

The four steps below are the reusable part — what to copy when
`BTCUSD`, `ETHUSD`, `SOLUSD` and `PAXGUSD` come off the shelf.

1. **Measure the cell against M1 from its own export first.** Do not
   reason from the allowlist, the docs, or a previous session's reading:
   `data/backtests/<SYM>_<MODE>_latest.json → expectancy_ci` is the only
   authority, and it is regenerated by the round.
2. **Never pin the SIGN of a regenerated export in a test.** A test that
   asserts "this export reads negative" rots the moment the round
   re-runs the window — it tests the data, not the code. Pin the
   invariant instead (export readable; cell refused at the allowlist).
   This has already bitten once (DOGE SWING flipped sign between
   consecutive re-runs of the same window).
3. **Distinguish "policy blocks it" from "the market blocks it".** All
   four of the in-scope findings were one of three kinds: allowlist,
   economics (fee share), or genuine signal scarcity. They need
   completely different answers, and only the first is a one-line
   change.
4. **A cell whose sign flips between re-runs of the same window has no
   edge to measure.** That is a finding, not noise to average away.
   Report the history, not the latest reading.
5. **Before changing anything, check whether the change was already
   measured.** Two of this push's three candidate iterations had already
   been run (managed exit, regime waiver). The saved engine time is the
   smaller benefit; the larger one is not re-deriving a settled verdict
   and quietly reversing it.
6. **Decompose a failing cell into its strategies — but do NOT treat the
   split as a prediction.** ⚠️ *This note originally said the opposite,
   and iteration 3 falsified it the same day. It is kept corrected
   rather than deleted, because the wrong version is the tempting one.*

   What is true: the per-strategy table tells you *where* a cell's loss
   sits, and a cell that looks broken is often one good strategy plus a
   bad one. "XRP SCALP is negative" is useless; "XRP SCALP is Order
   Block plus Donchian" locates the question.

   What is FALSE: that removing the apparently-weak strategy improves
   the remainder. Measured — with Donchian retired, XRP SCALP's
   surviving Order Block went to **net −8.3321, PF 0.8689, WR 27.78%**,
   *worse than the cell it was meant to rescue*. The strategies share
   the engine's decision path, so removing one changes which trades the
   others take. **A joint-run per-strategy split is attribution, not
   counterfactual.** The counterfactual only exists after a re-run.

   The operating rule that follows: a roster change is a HYPOTHESIS
   that costs an engine run to test, and it is reverted unless the
   re-run moves its target metric. Never ship it on the strength of the
   table that suggested it.

7. **Reverting is a result, not a failure to deliver.** Iteration 3
   consumed one run and produced a negative finding plus a restored
   config. That is the loop working as designed — the expensive outcome
   would have been keeping the change because the reasoning had sounded
   good and the run was inconvenient.

---

## 6. Paper-trading post-mortem (2026-10-12) — what we are actually losing to

The operator's question was "what are those paper trades we are losing
to". Read straight, the store says the account is down
**−50.77** with **206.80** paid in fees. Neither number survives
inspection, and the reason matters more than the number.

### Finding 1 — the losses are mostly bookkeeping, not strategy

`data/aegis.db` holds rows that cannot be real: a **−248.87** BTCUSD
loss and a **+731.04** XRPUSD win on a sub-$5 account, with the SAME
logical trades also booked at **−2.88** and **+5.89**. Five of 71
closed rows are exact duplicates of another row (`symbol`, `entry`,
`stop`, `pnl` all identical); the XRPUSD stop-outs of 2026-10-12 appear
as **four rows for two trades**. And the repo already archived **53**
such rows to `data/trades/archived_phantom_trades.jsonl`, which means
**this class of corruption has recurred after a previous cleanup.**

Until that is fixed:

- the **3-consecutive-loss halt** counts rows, so duplicates can trip it
  early or mask real losses;
- every per-symbol statistic (including the tables in §3) is a mixture
  of real trades and phantoms;
- a real-money gate asking "is this cell losing?" reads garbage.

**This is a P0 go-live blocker, not a curiosity.** See
`docs/REAL_MONEY_READINESS_CHECKLIST.md` items 0.1–0.2.

#### Finding 1 — resolved, and the original reading was wrong

Fixed 2026-10-12. The rows are dealt with, and more importantly the
*claim* above was corrected — because acting on the claim as written was
the dangerous move.

**What was tried first, and why it was wrong.** The store was deduped on
`(symbol, side, entry, exit_price)`, keeping the smaller |pnl|. That
deleted **9** rows and was wrong. Two pairs prove it, both from the live
store:

```
ids 128/129   XRPUSD 1.4243 -> 1.4139571428571427
    opened_at IDENTICAL to the microsecond
    (2026-10-11T22:26:23.783954), and the TradeLogger feed records BOTH
    closes under ONE signal id (XRPUSD-BUY-79dc898b910c, 08:21:38 and
    08:37:05).
    -> ONE position, closed and journaled TWICE.  A real duplicate.

ids 130/131   XRPUSD 1.4186 -> 1.4112785714285714
    opened_at 8.0 SECONDS APART (10:10:04.199278 vs 10:10:12.202556), and
    the feed carries TWO signal ids (XRPUSD-BUY-c5c77f452adb,
    XRPUSD-BUY-735e300f6e24).
    -> TWO positions that entered and stopped out at the same prices.
       Deleting one erases a real LOSS.
```

So "same prices twice" is **not** evidence of one trade, and describing
those rows above as "exact duplicates" was false: every one of them
differs in `timestamp` and/or `opened_at`. All 9 deleted rows were
restored from `data/aegis.db.bak_20261012_223614`.

**The rule that replaced it.** The identity is the **position**, not the
price: `(symbol, side, opened_at)`. Implemented in
`tools/reconcile_trades_db.py` (`dedupe_recloses`). Under it exactly
**one** row is a duplicate (id 129, the re-close above). The other 8 stay,
and the 5 clusters that merely share prices are **reported for a human,
never deleted**. The reasoning is asymmetric: a phantom *win* inflates
the account, but a deleted real *loss* understates drawdown — which is
the direction that kills an account.

**Reconciled against `data/trades/completed_trades.jsonl`.** Read-only,
report at `data/trades/reconciliation_report.json`. The two files are
**different populations, not copies of one**: 70 closed store rows / 62
distinct price keys against 49 ledger rows / 47 distinct, sharing only
24 keys. Forcing them to agree would delete real rows on one side or
invent them on the other, so the reconciliation asserts the one thing
both must satisfy — that neither side counts a trade twice — and it
found:

- **the double-close defect is live, not historical.**
  `XRPUSD-BUY-79dc898b910c` is written **twice** by the feed, 15 minutes
  apart, and the store held both. INSERT-only `TradeDatabase.save()` was
  the *old* cause; something was still closing one position twice on
  2026-10-12, and it will keep producing duplicates until it is found.
- one ledger group sharing prices across two signal ids (the 130/131
  pair) — separate decisions, correctly left alone.

**The 3-loss halt now counts unique trades.** Both halt counters key on
the trade's identity: `AutopilotRun.note_trade(trade_id=...)` — the
5-trades/day, 0.10 drawdown, 3-loss caps of §1 M3 — and
`PaperAutomation.note_closed` (the paper streak guard). A close delivered
three times is **one** loss, not three. Verified by negative control:
against the old counters, three copies of one loss halt the run
(`consecutive losses reached 3`) and pause paper entries.

**One more finding, and it is a safety gap, not a bug fix:**
`AutopilotRun.note_trade` has **no production caller**. `check_halt`'s
daily-drawdown half works (it reads the balance), but its
consecutive-loss half is never fed — the demo close path does not report
an outcome to the autopilot, so the **3-loss stop of M3 cannot fire in a
run**. The counter is now correct; it still needs an outcome feed.

**Still open:** the five price-collision clusters with no `opened_at`
(ids 58/59, 105/106/107/114, 108/109, 110/111, 112/113) are listed in the
report and await the operator — they need the ledger's `signal_id` and
`opened_at` backfilled before they can be judged; and the double-close
mechanism above needs finding.

### Finding 2 — the part that IS real, and what it teaches

The trustworthy subset in the record is the recent XRPUSD SWING
stop-outs:

```
2026-10-12  XRPUSD SWING  lev 65.6  pnl −0.0180  r −1.23  STOP LOSS
2026-10-12  XRPUSD SWING  lev 54.4  pnl −0.0120  r −1.16  STOP LOSS
```

Two trades, both stopped, each at **worse than −1.0R** (−1.16 to
−1.23) purely because fees land on top of the stop. Fees were **0.0033
on a 0.0180 loss — 19% of the loss.**

Three lessons, and only the first is a strategy lesson:

1. **A 1R stop is really a 1.2R stop once fees are counted.** Any gate
   or sizing rule that assumes −1R per loss is understating the real
   drawdown by ~20% on XRP at this scale. `decision/risk/fee_wall.py`
   fixes the *entry* side of this; the *stop* side has no equivalent
   floor.
2. **These were stopped at 54x–65x — i.e. at the raised sandbox cap.**
   Raising `SANDBOX_LEVERAGE_CAP` to 68x was the operator's call and is
   safe by construction (the liquidation guard still sits inside), but
   it *does* mean the rehearsal now takes the same stop-outs the live
   path will, at the same size. That is the point of raising it, and it
   is also why the −1.2R fee drag now shows up where it did not at 25x.
3. **Do not read the −50.77 total as a strategy verdict.** Two of the
   in-scope cells are measured positive on their own exports; the
   negative total is contaminated. Fix the ledger first, then judge.

### What this changes in the plan

- **P0.1/P0.2 move to the top of the checklist** — above every strategy
  question, because a wrong ledger invalidates the answer to every
  strategy question.
- **A fee-aware stop floor is now a candidate iteration** (XRP and DOGE
  both): if a loss is 1.2R in practice, the risk per trade is ~20%
  higher than the model says, and either the stop or the target must
  absorb it.
- **The maker-entry result (iteration 2) is reinforced**: fees are 19%
  of a single loss on XRP SWING, so the cost line is not a SCALP-only
  problem.

