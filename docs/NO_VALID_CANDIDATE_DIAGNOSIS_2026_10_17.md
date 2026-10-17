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
* **The split is not bit-reproducible across runs.** Two consecutive runs
  within the same minute matched exactly, but runs a few minutes apart on
  the same window moved DOGEUSD SWING between 101/37 and 110/28
  (no-direction / floor-only), and DOGEUSD SCALP between 98/40 and
  104/34; XRPUSD stayed at 135/3 and 130/8. Something in the analysis
  path is wall-clock or persisted-state dependent. Treat the split as
  ±7 ticks, and re-run before quoting a count.
  The *conclusion* — no floor change produces a ready tick — held in
  every run because it is structural (`verdict_engine` tiers) and the
  measured maximum confidence (60–62 on DOGE, 49/64 on XRP) never
  reached the gradeable threshold (75 SWING / 70 SCALP).
* Nothing here places, cancels or arms anything: `backtest=True` keeps
  the order path unreachable.
