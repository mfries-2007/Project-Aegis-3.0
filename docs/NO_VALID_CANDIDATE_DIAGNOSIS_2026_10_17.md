# Why every tick dies at `no_valid_candidate` — XRPUSD / DOGEUSD

Measured 2026-10-17 with `tools/no_valid_candidate_diagnosis.py`, a new
read-only walk of the archive through the real decision path
(`analyze(..., backtest=True)`, so the order path is unreachable).

Window: the newest **1,200 1m candles**, stride 8, balance **0.40** (the
configured wallet). 138 ticks per cell. Total run time ~25 s for all four.

## Result

One run. The DOGEUSD cells are **not** bit-reproducible run to run (see
the limits at the end): three runs of DOGEUSD SWING on this same window
gave 101/37, 110/28 and 103/35 (no-direction / floor-only). The XRPUSD
cells were stable at 135/3 and 130/8. Every run agreed on the two things
that decide the answer: **0 structural refusals** and **0 ready ticks at
any floor**.

| cell | no strategy direction | direction, floor only | structural | max confidence | their verdicts | ready at floor 40 |
|---|---|---|---|---|---|---|
| XRPUSD SWING | 135 (97.8%) | 3 (2.2%) | **0** | 49 | NO TRADE ×3 | **0** |
| DOGEUSD SWING | 110 (79.7%) | 28 (20.3%) | **0** | 60 | NO TRADE ×27, WATCH ×1 | **0** |
| XRPUSD SCALP | 130 (94.2%) | 8 (5.8%) | **0** | 64 | NO TRADE ×6, WATCH ×2 | **0** |
| DOGEUSD SCALP | 104 (75.4%) | 34 (24.6%) | **0** | 62 | NO TRADE ×28, WATCH ×6 | **0** |

`execution_ready` is 0/138 in every cell, as recorded before. What this
walk adds is *which* population each tick belongs to and what a threshold
change would actually buy.

## Finding 1 — entry supply is the blocker, and it is not close

75–98% of ticks have **no strategy direction at all**: no enabled
strategy produced a side. That is the same population the earlier
`strategy_no_setup` label counted. Nothing downstream — floor, verdict,
confirmations, liquidation, balance — can act on a tick with no setup.

**Funding does not touch this.** Zero ticks in any cell were refused by a
structural gate (leverage, margin, portfolio/performance risk). Every
directional candidate's *only* refusal was the confidence floor. So a
larger balance cannot create a single tick: money buys none of the
missing setups.

## Finding 2 — lowering the floor converts deaths into valid, ungradeable ticks

The obvious lever is the floor (70–80 by strategy). It does not work:

* at floor 40 (below every configured floor) the counts become
  3 / 25 / 8 / 30 **valid** ticks in this run (DOGEUSD cells move with
  the run-to-run variance above) — and **0 ready** in every run of every
  cell;
* every floor-only tick is graded `NO TRADE` or `WATCH`, and
  `execution_ready` requires `EXECUTE` / `HIGH CONVICTION` / `GOOD`.

The reason is the verdict ladder in `decision/verdict_engine.py`:

| mode | WATCH needs | GOOD needs |
|---|---|---|
| SWING | confidence ≥60, edge ≥60 | **confidence ≥75**, edge ≥65, quality A+/A/B, risk <35 |
| SCALP | confidence ≥55, edge ≥55 | **confidence ≥70**, edge ≥62, quality A+/A/B, risk <35 |

The same composite `confidence` is compared at both gates (the floor in
`decision/trade_candidate.py`, then `verdict.calculate(confidence, …)` in
`decision/decision_engine.py`). Measured maxima are **49 / 60 / 64 / 62**
against a GOOD threshold of **75 (SWING) / 70 (SCALP)**. The tape is 5–26
points short of the first gradeable tier, so a floor change can only
produce validity, never readiness.

## Finding 3 — the floor and the ladder disagree (dead band)

The entry floor sits **below** the GOOD threshold for several roster
entries, which makes a band of scores that can be *valid* but can never
be *execution_ready*:

* SWING, floor 70 vs GOOD 75 — `MACD Momentum`, `ADX Pullback`,
  `Order Block`, `Liquidity Sweep`, `CHOCH` (XRP and DOGE) admit 70–74
  scores the verdict engine can only grade `WATCH`;
* SWING, floors 75–80 — those entries sit at or above GOOD, so the band
  is the 75–79 sliver where quality/edge still fail;
* SCALP reversion ports with floors 62–65 vs GOOD 70 — a 62–69 score is
  valid and ungradeable by construction.

This is not the cause of today's zero (nothing reaches 70 at all), but it
is a trap for the next threshold tune: lowering a floor into the band
looks like it "admits trades" and provably cannot.

## What would have to change

1. **The tape, or the setup conditions that read it.** `execution_ready`
   cannot be non-zero while 75–98% of ticks carry no direction. The
   measured requirement is a setup whose composite clears **75 (SWING) /
   70 (SCALP) with edge ≥65/62** — i.e. a trend/expansion regime, or a
   setup definition that fires in the current one. This is a strategy
   change, not a threshold change.
2. **The confidence/edge components, not their floor.** The gap is in
   the score itself (max 49–64). Either the components that cap it are
   mis-weighted for these instruments, or the setups being detected are
   genuinely weak — those are different repairs and this walk does not
   separate them. The next measurement is per-strategy fire counts and
   the component breakdown of the highest-scoring ticks.
3. **Do not lower the floor.** Measured: floor 40 yields 0 ready. It
   would also enlarge the dead band in Finding 3.
4. **Do not fund the account for this.** Zero structural refusals means
   balance is not on the critical path at this layer.

## What this does not establish

* The walk is archive-based, not live; live NONE-vs-archive differences
  (feed age, forming bar) are not in these numbers.
* 138 ticks per cell over ~20 h of 1m tape is a sample, not a season.
* **The archive is LIVE, and that is why counts moved.** A running scan
  loop rewrites `data/candles/*` every minute (measured 2026-10-17:
  mtimes advancing exactly 60 s apart), so `candles[-1200:]` is a
  DIFFERENT window on every run. The analysis is deterministic: two runs
  70 s apart from one frozen slice (`--snapshot`) produced identical
  counts, and only the elapsed-time header differed. Earlier runs moved
  by up to 9 ticks because the tape had advanced, not because anything
  in the decision path is wall-clock dependent.
  The tool now prints the window bounds (`[first..last]` epoch) so a
  count is only comparable when the window matches, and `--snapshot` /
  `--save-snapshot` freeze a slice for reproducible runs. Re-measure
  with a snapshot before quoting any number.
  The *conclusion* — no floor change produces a ready tick — held in
  every run because it is structural (`verdict_engine` tiers) and the
  measured maximum confidence never
* Nothing here places, cancels or arms anything: `backtest=True` keeps
  the order path unreachable.

## 5. Component breakdown — setups, not weights

Measured 2026-10-17 on directional ticks only (the ticks that had a side),
stride 8 over the newest 1,200 1m candles. `confidence` is

    0.30 * base + 0.30 * confluence + 0.20 * ai/setup
    + 0.10 * trend_strength + 0.05 * regime + 0.05 * volatility

and `score_breakdown` already records the setup half (`Trigger`,
`Pullback`, `Volume`, `MTF`, `RiskReward`, `Structure`, `Setup`).

| cell | directional ticks | median conf | confluence | trend | vol | ai total | Trigger=0 | Pullback=0 | MTF=0 |
|---|---|---|---|---|---|---|---|---|---|
| DOGEUSD SWING | 33 | 46 | 33 | 80 | 2 | 40 | **33/33** | 22/33 | **33/33** |
| XRPUSD SWING | 2 | 49 | 43 | 70 | 2 | 30 | **2/2** | 2/2 | **2/2** |
| DOGEUSD SCALP | 39 | 47 | 33 | 60 | 2 | 35 | **39/39** | 28/39 | **39/39** |
| XRPUSD SCALP | 5 | 51 | 45 | 80 | 2 | 35 | **5/5** | 4/5 | **5/5** |

**The two 30% terms are both starved.** Confluence sits at a third of its
scale (33–45 of 100) and `Trigger` and `MTF` are **zero on 100% of
directional ticks in every cell** — those are the components that make a
setup a setup. Trend strength is healthy (60–80) at only 10% weight, and
volatility contributes 2/100 because the tape is `VERY_LOW`.

The ceiling is the answer to "weights or setups". Take the measured
medians and allow the two unobserved terms (`base`, `regime`) to be
**perfect**:

    DOGEUSD SWING: 30 + 9.9 + 8.0 + 8.0 + 5.0 + 0.1 = 61
    XRPUSD SWING : 30 + 12.9 + 6.0 + 7.0 + 5.0 + 0.1 = 61

61 against a `GOOD` threshold of 75. **No defensible reweighting closes a
14-point gap**; shifting weight from the setup terms onto trend strength
would raise the number by manufacturing it, which is the failure mode
this report exists to avoid. `Trigger` and `MTF` have to fire.

So the answer to the question that opened this document: the detected
setups, not the weights. Both fixes that look cheap — lower the floor,
reweight the score — are measured dead ends; the tape has to produce
triggered, multi-timeframe-confirmed setups, or the strategies have to
look for ones this tape actually contains.
