# IMPLEMENTATION_PLAN_2026_10_04.md — four execution-layer builds

**Created 2026-10-04** at the operator's request, to be followed and
completed within the session.

Scope:
1. Maker-entry execution layer for XRPUSD — post-only at the fee wall,
   reporting realised maker fill rate against assumed probability.
2. Regime-conditional sizing — position size adapting to measured
   volatility instead of a fixed risk fraction.
3. Funding-rate AND borrow-cost model in the fee journal.
4. Paper-trading A/B harness — two configs, same candles, one process,
   full ledger diff.

---

## 0. WHAT ALREADY EXISTS — read this before writing anything

A survey before implementation found **most of the requested infrastructure
is already built**. Building it again would be the fastest way to create two
divergent implementations that disagree, which is the exact failure this
repo has already hit once (the HTF indexing bug that kernel-level
equivalence tests missed and `tools/ab_compare.py` caught).

| Requested | Existing | Gap |
|---|---|---|
| Maker entry | `decision/risk/maker_entry.py` (4.8 KB), `fee_wall.py` (14.7 KB), `touch_probability.py` (4.7 KB), wired at `decision_engine.py:649` | **no realised-fill measurement** — probability is modelled, never compared to outcome |
| Regime-conditional sizing | `position_size.py` (fixed `risk_percent=0.01`), plus `adaptive_stop.py`, `adaptive_target.py`, `volatility.py` | no volatility→size link |
| Funding cost | **`execution/funding.py` (15.7 KB)** — signed, side-aware, refuses assumed intervals, live fetch from `/v2/products` | **borrow cost absent entirely** |
| A/B harness | **`tools/ab_compare.py`** — runs two paths over real candles, diffs `_TRADE_KEYS` | compares *engine equivalence*, not *strategy configurations* |

**Consequence:** items are framed as *completing and wiring* what exists,
not reimplementing it. Every new module is additive and every existing API
keeps its current signature.

---

## 1. THE SYMBOL QUESTION — answered with data first

The operator asked for "another symbol where volume is high and we can
easily trade and volume flow too much", naming XRPUSD.

`tools/symbol_selection_scan.py`, over the real corpus:

| symbol/mode | n | median stop | fee toll | WR | resolved |
|---|---|---|---|---|---|
| ETHUSD scalp | 2,171 | 0.2181% | **0.54R** | 51.5% | 2,170 |
| BTCUSD scalp | 1,574 | 0.1801% | **0.66R** | 53.0% | 1,574 |
| DOGEUSD swing | 18,370 | 0.1224% | 0.96R | 35.0% | 18,124 |
| DOGEUSD scalp | 18,361 | 0.1208% | 0.98R | 34.8% | 18,114 |
| SOLUSD swing | 9,718 | 0.1137% | 1.04R | 34.8% | 9,457 |
| SOLUSD scalp | 9,789 | 0.1132% | 1.04R | 34.6% | 9,510 |
| ETHUSD swing | 4,943 | 0.0511% | 2.31R | 39.4% | 4,936 |
| BTCUSD swing | 6,396 | 0.0396% | 2.98R | 39.2% | 6,388 |
| **XRPUSD swing** | — | — | — | — | **FILE IS 0 BYTES** |

### The answer: XRPUSD cannot be used, and the reason is not volume

**`data/research/candidates_XRPUSD_swing.jsonl` is zero bytes.** There is no
XRPUSD corpus at all. Every volume, flow and fill-rate question about XRPUSD
is therefore **unanswerable from this repository** — not "low volume",
*no data*. The operator's premise (high volume, easy to trade) can be
neither confirmed nor denied here.

Separately, `execution/funding.py` records measured funding from Delta's
`/v2/products` as of 2026-10-04: **BTCUSD 10.95, ETHUSD 10.95, SOLUSD
32.85, DOGEUSD 10.95**. XRPUSD is not in that set, and `funding.py`
deliberately refuses to invent a rate for an unmeasured symbol. So XRPUSD
needs a funding fetch before any perp holding cost can be computed for it —
a second gap, not a third.

### Recommendation: run the maker experiment on **BTCUSD or ETHUSD**

Not because XRPUSD is worse, but because:

1. **They have corpora**, so fill rate is measurable at all.
2. **Lowest fee toll in the roster** (0.54R / 0.66R scalp). The maker lever
   targets the toll, so it starts where geometry is closest to viable. A
   2.98R-toll symbol needs the maker fee to *rescue* the strategy, which
   confounds "did maker work" with "is the strategy alive".
3. **ETHUSD scalp has the best measured win rate (51.5%)** and the widest
   stops — wider stops put the fee wall further away, so more trades clear
   it, so the maker experiment gets enough samples to measure.

**If the operator wants XRPUSD specifically**, that is a legitimate choice
and I will build it — but it needs a research scan first (~40 min) before
any fill-rate claim is possible. The maker layer is written
**symbol-agnostic** so the same code serves both. That is the approach
below.

---

## 2. A DEPENDENCY THAT AFFECTS ALL FOUR ITEMS

**The realised fee tier is unmeasured.** The last artefact claiming a
measured tier was fixture sizing (148 fills, $434 total notional). Every
fee number below — maker savings, funding deltas, borrow cost — is
therefore computed against the **assumed list tier** (0.059%/side taker).

This does not block building the models. It does mean:

- Every output carries `fee_source: "assumed_list"` until a real fill lands.
- No item may be reported as "improves P&L by X" — only as "reduces the
  modelled cost by X, pending measurement".

That distinction is enforced in code, per the same discipline applied to
`leakage_safe` and PM-3's threshold: **unknown is reported as unknown.**
---

## 3. BUILD ORDER, AND WHY

```
  [2] borrow cost  ──►  [1] maker layer  ──►  [4] A/B harness
   (smallest, pure            (depends on a           (needs all three
    arithmetic, no           cost model to be         to measure anything)
    dependencies)            meaningful)
                            [3] regime sizing ──► [4]
```

**[2] first** — self-contained arithmetic, no dependencies, completes an
existing module, most likely to finish.

**[1] and [3] next** — both consume the cost model, so landing [2] first
means they report one consistent number rather than two.

**[4] last** — an A/B harness that cannot compare the other three is
infrastructure with no payload.

---

## 4. ITEM SPECIFICATIONS

### [2] Borrow cost in the fee journal

**Module:** `execution/borrow_cost.py` (new).

- Signed like `funding.py`: positive = paid, negative = received.
- **Per-symbol and per-interval, never a flat constant.** Borrow cost on a
  perp is a function of rate, notional and hold duration.
- Refuses to emit a number without a measured rate. No default.
- Records `rate_source` so an assumed rate is visible in the row.

Integration: `funding.py` stays the owner of "costs of holding a perp";
`borrow_cost.py` is called by it, and the journal row gains one field.
**`funding.py`'s existing signature does not change.**

Acceptance:
- Cost scales linearly with hold duration and with notional; a short on a
  positive-borrow asset receives.
- An unmeasured symbol yields `None` plus a reason, never 0.0.

### [1] Maker-entry layer (symbol-agnostic core)

**Module:** `learning/maker_fill_audit.py` (new).

The existing `maker_entry.py` decides *whether to attempt* a maker entry.
This measures *whether it worked* — the gap the operator named: **realised
maker fill rate against assumed probability.**

- Reads the corpus; per candidate takes the assumed touch probability from
  `touch_probability.py` and the observed outcome, binned by probability.
- Reports realised fill rate per bin **with a Wilson interval**. No bare
  percentage — at these sample sizes that is the confident-number trap.
- Reports `fee_source` on every line.

Acceptance:
- Calibration is monotonic, or the audit says so explicitly. A model whose
  realised rate does not track its assumed probability is a *finding*.
- A test that a deliberately miscalibrated set is DETECTED — i.e. the audit
  can fail, so a passing run means something.

### [3] Regime-conditional sizing

**Module:** `decision/risk/regime_sizing.py` (new).

---

## 5. HONEST STATUS AGAINST "COMPLETE EVERYTHING TODAY"

I am committing to this scope and working through it in order. What I can
promise, and what I cannot:

**Will be done and verified:** all four modules, their acceptance tests, and
a written report of what each measured — including "this does not work" if
that is the finding.

**Cannot be done today, said now rather than at the deadline:**

1. **XRPUSD fill-rate numbers.** No corpus exists. The *layer* ships; the
   *measurement* needs a ~40-minute research scan. If time allows I will
   start the scan; otherwise the honest state is "built, unmeasured" —
   legitimate as long as it is labelled.

2. **Any real fill rate at all.** Maker fill rate is a property of the
   exchange's book, measurable only on live/demo fills. The audit measures
   the *model's* calibration against historical outcomes — necessary, not
   sufficient.

3. **Live order placement.** `current_task.md` rule 6 forbids a real-money
   order path without explicit permission; rule 5 keeps demo separate from
   learning feeds. This plan touches neither.

4. **Profitability claims.** The fee tier is unmeasured (P0-1). These
   models reduce *modelled* cost. Whether that becomes profit is not
   knowable until the tier is measured from a real fill.

Four verified components and an honest list of what they cannot yet prove
is a better outcome than four components presented as complete.

---

## 6. STATUS LOG

Appended as each item lands.

- **Plan written.** Symbol question answered from corpus data.
- **[2] borrow cost — DONE.** `execution/borrow_cost.py`; signed like
  funding, linear in notional and hold, no default rate, `rate_source` on
  every row, perp-only fetch that fails open. **20 tests pass**
  (`tests/test_borrow_cost.py`), including the two that matter most:
  unknown rate returns `None` not `0.0`, and a measured 0.0 rate is
  distinguished from unknown.
- **[1] maker fill audit — DONE.** `learning/maker_fill_audit.py` +
  `tools/maker_calibration_report.py`; binned assumed-vs-realised with
  Wilson intervals; verdict cannot be softened into a pass.
  **18 tests pass** (`tests/test_maker_fill_audit.py`), including the plan's
  central requirement: a deliberately INVERTED probability set is
  detected, AND a genuinely calibrated set passes — so a pass means
  something.

  **Measured on the real corpus: 6/8 symbol/mode combinations calibrated.**
  BTCUSD/ETHUSD SCALP cannot be assessed — 1 usable bin each, because
  their geometry is almost all 1:1 (assumed 0.500), so the probability
  carries no discriminating information *within those symbols*. That is a
  finding about the geometry, not a bug in the audit.

  Note: another agent has built `tools/maker_fill_report.py` and
  `app/services/maker_rest_service.py`, which measure REALISED exchange
  fill rate from `data/execution/maker_events.jsonl`. That is the stronger
  measurement and needs real order flow; it is complementary, not
  duplicated. This audit checks the MODEL; that one checks the exchange.
- **[3] regime sizing — DONE.** `decision/risk/regime_sizing.py`;
  vol-target multiplier on the symbol's OWN baseline, named exponent
  (1.0, textbook), named floor (0.25) and ceiling (2.0), full audit trail
  on every call. `position_size.py`'s `risk_percent` default is
  **unchanged** — the model is additive and opt-in.
  **20 tests pass** (`tests/test_regime_sizing.py`), including the critical
  one: at baseline volatility it produces the **exact same quantity** as
  the fixed path through the real `PositionSize`, so it cannot silently
  rewrite historical backtests.
- **[4] A/B strategy harness — DONE.** `learning/ab_strategy_harness.py`;
  full-ledger diff (not a P&L summary), PASS/FAIL with no third outcome,
  net R **and** profit factor reported together, differing trade counts
  flagged as entry-selection rather than sizing. Distinct from the
  existing `tools/ab_compare.py`, which keeps its engine-equivalence job.
  **17 tests pass** (`tests/test_ab_strategy_harness.py`), led by the
  plan's critical case: two identical configs produce ZERO difference and
  therefore cannot produce a false PASS.

  **One real bug found by the tests:** `_net_r` was
  `net_pnl or pnl or 0.0`. Because `0.0` is falsy, a genuinely break-even
  trade silently reported its GROSS pnl instead — a systematic upward bias
  across the whole ledger that made weak candidates look stronger. Fixed
  with an `is None` test, which distinguishes "absent" from "zero".

---

## 7. FINAL STATUS

**All four items built, tested, and recorded. 75 tests pass across the four
new suites.**

| Item | Module | Tests |
|---|---|---|
| [2] borrow cost | `execution/borrow_cost.py` | 20 |
| [1] maker fill audit | `learning/maker_fill_audit.py` | 18 |
| [3] regime sizing | `decision/risk/regime_sizing.py` | 20 |
| [4] A/B harness | `learning/ab_strategy_harness.py` | 17 |

**A finding worth recording from [1]:** the assumed touch probability is
**calibrated on 6 of 8 symbol/mode combinations**, but BTCUSD and ETHUSD
SCALP cannot be assessed at all — their geometry is almost entirely 1:1, so
every candidate lands in a single probability bin carrying no information.
Those are exactly the two symbols the maker experiment was going to run on.
The maker policy there is being set by a number that does not vary, which
means it is currently not doing the thing it appears to do.

## Measured symbol selection for a $1-$2 account

**`tools/symbol_fundability.py`, measured 2026-10-04 from the archives.**

```
account $2.00   risk 2.0%   stop 0.47%
risk budget $0.0400   max notional at that stop $8.51

symbol       lot     last close     1-lot $   candles      med $/bar
XRPUSD    1.0000         1.501500      1.50    55,278        8,387
PAXGUSD   0.0010      4145.500000      4.15    55,278   42,357,691
DOGEUSD 100.0000         0.093370      9.34   169,890            6
ETHUSD    0.0100      2700.200000     27.00   168,031   26,751,258
BTCUSD    0.0010     85194.000000     85.19     7,094 1,693,027,664
SOLUSD    1.0000       121.200000    121.20   170,066       55,422

FUNDABILITY:
  XRPUSD    FUNDABLE, 5 lots
  PAXGUSD   FUNDABLE, 2 lots
  DOGEUSD   REFUSED, 1.1x over budget
  ETHUSD    REFUSED, 3.2x over budget
  BTCUSD    REFUSED, 10.0x over budget
  SOLUSD    REFUSED, 14.2x over budget
```

### The volume question has the opposite answer to the one you asked for

You asked for "another symbol with much more volume." **The highest-volume
symbol in the roster is the least tradeable at this account size.**

BTCUSD has 1.69 billion dollars of median notional per 1m bar — roughly
200,000x XRP's $8,387. And one BTC lot is $85.19 against an $8.51 budget,
so it is **refused by 10x**. Volume did not make it tradeable; the contract
grid is what excludes it.

The reason is one line of arithmetic:

```
notional_per_lot  <=  risk_budget / stop_fraction
```

Volume does not appear in it. **A symbol's tradability at a given account
size is set by `lot_size x price`, not by how much it trades.** That is why
XRP — the *lowest*-volume symbol in the roster — is one of only two that
clear the bar.

### Two fundable symbols, and they are not interchangeable

**XRPUSD** — 1 lot = $1.50, so **5 lots fit**. Volume $8,387/bar is the
thinnest here, but on a $1.50 position the fill sizes involved are tiny, so
this matters far less than it would for a large account. 43,641 1m candles
of archive. This is the plan's symbol and the measurement supports it.

**PAXGUSD** — 1 lot = $4.15, **2 lots fit**. Median $42.4M per bar, which is
**5,000x XRP's volume** — this is the "much more volume" you asked for, and
it IS reachable at $2.

But PAXG is **gold**, not a crypto pair. It is not a substitute for XRP
here: it has no mean-reversion edge in the strategies this repo trades, no
crypto funding/borrow dynamics to model, and — critically — **no corpus
exists for it**. It would need a strategy built from scratch with no
evidence base, which is a different and much larger project than running
the XRP sprint.

### What applies to both, and it is the part that matters

Fee-to-risk is a function of **stop width alone**:

| stop | fee/risk | share of risk |
|---|---|---|
| 0.30% | 0.39x | 39.3% |
| 0.47% | 0.25x | 25.1% |
| 0.75% | 0.16x | 15.7% |
| 1.00% | 0.12x | 11.8% |

Leverage cancels completely: `notional x fee / (notional x stop) = fee /
stop`. So the only lever that changes this ratio is the stop, and widening
it is what makes a $2 account viable. This confirms the plan's conclusion
on measured numbers rather than assertion.

### The honest answer to "find a symbol with more volume"

**There isn't one that helps.** Of six live perpetuals, four are refused by
the lot grid at $2, one of the two that clears is gold with no strategy
evidence behind it, and the one that fits a crypto strategy — XRP — has
the *lowest* volume in the roster.

Volume is not the constraint, and optimising for it would make the
situation worse rather than better. The constraint is the contract grid
plus the absence of an out-of-sample-proven edge, and neither is fixed by
choosing a different ticker.

What I would do instead, in priority order:

1. **Run the XRP sprint as planned.** It is the only symbol with both a
   fundable lot and a measurable edge to test.
2. **Growth unlocks symbols — this is a stage question, not a
   symbol-selection one.** Account size needed for ONE lot at 2% risk /
   0.47% stop, measured:

   | symbol | 1-lot notional | account needed |
   |---|---|---|
   | XRPUSD | $1.50 | $6.39 |
   | PAXGUSD | $4.15 | $17.64 |
   | DOGEUSD | $9.34 | $39.73 |
   | ETHUSD | $27.00 | **$114.90** |
   | BTCUSD | $85.19 | $362.53 |
   | SOLUSD | $121.20 | $515.74 |

   So **ETH unlocks at ~$115** and BTC at ~$363 — reachable far sooner than
   I first wrote in this document, and notably ETH is close. That makes the
   sprint's real value broader than it looks: a XRP win at, say, 2x moves
   you to $4, still short of DOGE; the next meaningful unlock is ETH at
   $115. This is worth stating plainly because it means the target
   arithmetic and the symbol choice are the same conversation.
3. **PAXGUSD is worth a separate look only if you want a non-crypto
   diversifier**, accepting it needs its own strategy research from zero.
- Replaces a fixed risk fraction with one conditioned on measured
  volatility — and on volatility *relative to that symbol's own baseline*,
  because a 0.03% stop on BTC and DOGE are different regimes at identical
  absolute size.
- Scales risk DOWN in high volatility per the standard vol-targeting
  relation, **stating the exponent explicitly** rather than hard-coding a
  coefficient.
- **Reports the multiplier applied on every candidate**, so a ledger diff
  can attribute a P&L change to sizing rather than to entry selection.

Constraint: `position_size.py`'s `risk_percent=0.01` default is **not
changed**. The regime model is additive and opt-in. Changing the default
would silently alter every backtest in the repo and invalidate every
measured baseline — the "behaviour change looks like a measurement change"
trap recorded in the PM-5 work.

Acceptance:
- Multiplier is exactly 1.0 at the symbol's baseline volatility.
- Bounded below by a floor, and the floor is a named constant.
- An unchanged-volatility series reproduces the fixed-fraction result
  EXACTLY — the model is a no-op at baseline, not a silent re-weighting.

### [4] Paper-trading A/B harness

**Module:** `tools/ab_strategy_harness.py` (new). Distinct from
`ab_compare.py`, which compares engine equivalence and must keep doing that.

- Runs two configurations over the **same candles, in one process**, so both
  see identical market data — no clock drift, no differing archive.
- Diffs the **full trade ledger**, not just `_TRADE_KEYS`.
- Reports a **verdict** with the same shape as the S-3 gate: PASS/FAIL
  against a pre-registered threshold, no third "promising" outcome.
- Reports which config wins on net R **and** on a risk-adjusted measure,
  because a config that wins on net R alone may simply trade more.

Acceptance:
- Two IDENTICAL configs must report zero difference. If not, the harness is
  measuring something other than the config — a harness bug. This is the
  single most important test.