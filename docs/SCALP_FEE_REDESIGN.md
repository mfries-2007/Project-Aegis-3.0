# Scalp SL/TP Redesign — Beating the Fee Wall

**Status:** implemented in `decision/risk/scalp_geometry.py` + the decision
engine (2026-09-20); backtest-level validation pending the next round.
**Source:** `tools/fee_geometry_model.py` sweeps over the candle archives.

**Validation run 2026-09-20 (gate 2: RE-RUN DONE):**
`python -m tools.fee_geometry_model --symbol ETHUSD --timeframe 5m
--stop-atr 2.2 --timeout 720 --entry-every 5 --max-r 4.0` on the full
86,403-candle archive: fee share of the average gross move falls from
**142–217% (old 0.75×1m-ATR anchor) to 18–26%**, crossing the 25% gate
at TP ≥ 1.5R; at the chosen 3R target it is **20%** (was >130%). With-fee
expectancy stays negative on *random* entries at every R (as predicted:
geometry stops the bleed, the signal layer must supply the edge —
zero-fee avgPnL at 3R is +0.23 on random entries, i.e. crude 5m
persistence already favors the wider frame).

**Round-order caveat (2026-09-20):** the in-flight round runs
BTC swing → ETH swing → BTC scalp → ETH scalp; the geometry change
landed during BTC swing, so only the **BTC scalp** and **ETH scalp**
launchers run the new 5m geometry. The old-geometry BTC scalp export
is snapshotted at
`data/backtests/BTCUSD_SCALP_baseline_old_geometry_2026-09-18.json`
for the before/after comparison. Gate 1 (backtest the new geometry
against the baseline) reads the new BTC/ETH scalp exports vs that
snapshot; gate 3 (≥ 30 demo trades with positive net expectancy)
collects from the demo automation going forward.

## The wall, measured

Round-trip taker fee (0.05% × 1.18 GST, both sides) = **0.118% of
notional** — at ETH ≈ 2455 that is ~2.55 units per 1.0 ETH per trade;
at BTC ≈ 80,800, ~95.4 units per 1.0 BTC.

Current scalp geometry (SL ≈ 0.75 × ATR14, TP ≈ 2R):

| Metric | BTC | ETH |
|---|---|---|
| SL distance | ~27 units (0.034%) | ~0.96 units (0.039%) |
| Fee as % of the average gross move | **195–264%** | **142–217%** |
| Zero-fee expectancy first positive at | 1.5 R | 1.25 R |
| With-fee expectancy positive anywhere in 0.25–4 R sweep | **never** | **never** |

A scalp whose stop is 0.03–0.04% from entry cannot win: the fee is
3–6× the entire stop distance. This is not a strategy-quality problem
— the geometry is unwinnable before signals even matter.

## What the sweeps show (stop-width × TP, market geometry, no signal)

| stop | TP | fee/move (ETH) | fee/move (BTC) | with-fee avg PnL |
|---|---|---|---|---|
| 0.75 ATR | 1R | 217% | 264% | negative everywhere |
| 1.5 ATR | 2R | 81% | 97% | negative |
| 2.5 ATR | 2R | 50% | 64% | negative |
| 2.5 ATR | 3R | **45%** | 61% | negative, shrinking |
| 4.0 ATR | 3R | 31% | 39% | BTC gross turns **positive** (+34/unit), fees eat it |

Two honest conclusions:

1. **Wider stops shrink the wall** — fee share falls ~7× from
   0.75→4.0 ATR stops. This is the single strongest lever.
2. **Geometry alone does not create profit.** With random entries the
   gross expectancy is ≈ 0; widening stops just bleeds slower. The
   edge must come from the signal layer; geometry's job is to stop
   fees from guaranteeing a loss before the edge can express itself.

## The design rule

**Fees ≤ 25% of a WIN ⇒ TP distance ≥ 0.45% of notional** (0.118 / 0.45
≈ 26%). With TP at 3R, that means **SL distance ≥ 0.15% of notional**.
Measured 5m ATRs make the concrete anchor: **SL = 2.0–2.5 × ATR14 on
the 5m chart** (ETH ≈ 11–14 units ≈ 0.45–0.55%), not 0.75 × ATR14 on
1m (≈ 1.35 units ≈ 0.05%).

### Concrete target distances (at current volatility)

**ETHUSD** (≈ 2455; 1m ATR14 ≈ 1.80, 5m ATR14 ≈ 5.45 — measured on the
archive's last 500 candles):

| | SL | TP (3R) | TP (4R) | fee share of win |
|---|---|---|---|---|
| current 1m scalp | 1.35 (0.055%) | 2.7 (0.11%) | — | >130% — dead |
| **proposed 5m "mini-swing" (2.2×5m ATR)** | **12 (0.49%)** | **36 (1.47%)** | 48 (1.95%) | **~8–10%** |

**BTCUSD** (≈ 80,800; 1m ATR14 ≈ 36.5 — thin archive, indicative):

| | SL | TP (3R) | TP (4R) | fee share of win |
|---|---|---|---|---|
| current 1m scalp | 27 (0.034%) | 55 (0.068%) | — | 350% — dead |
| **proposed 5m "mini-swing" (2.2×5m ATR)** | **~180 (0.22%)** | **~540 (0.67%)** | ~720 (0.89%) | **~11%** |

Holding times move from minutes to roughly 1–8 hours. That is the
price of the fee schedule — on Delta India taker-taker, **no strategy
whose average winner is under ~0.4% of notional can clear costs**,
whatever its win rate.

### Supporting levers

1. **Maker entries where strategies already wait for levels**
   (Pullback, FVG, order-block retests): a resting limit at the level
   pays maker instead of taker on entry — roughly a 30% round-trip
   reduction (verify Delta's maker tier on the fee page before
   relying; demo fills make this measurable for free).
2. **Trade budget as a fee budget.** At 0.118%/round trip, 10 trades =
   1.18% of notional burned. The session cap (`MAX_TRADES_PER_SESSION`)
   is now a cost control, not just a risk control: keep automated demo
   frequency ≤ 3–5/day per symbol until evidence says otherwise.
3. **Timeout widening:** unresolved entries close at 240 candles (1m);
   at 5m geometry raise to ~720 candles so timeouts don't force
   sub-fee exits.

## Proposal (what changes)

- SCALP mode's geometry: SL = **2.0–2.5 × ATR(5m)**, TP = **≥ 3R**,
  structural level buffers preserved as *entry triggers*, not the
  stop anchor. Effectively scalps become **5m mini-swings**.
- SWING mode: unchanged (its wider geometry already clears the wall;
  confirm with tomorrow's fixed-engine round).
- 1m-only scalp entries: **stay paused for real money** regardless of
  backtest results — the arithmetic above does not forgive them.
- Implementation lands in `strategy/helpers.py` (SL anchor) + the
  decision engine's TP fallback (currently 2R) **only after** the
  fixed-engine 4-launcher round re-establishes the baseline — one
  change at a time, with the old numbers on record.

## Validation gates

1. Fixed-engine backtest round (first: tomorrow 06:00) — baseline on
   current geometry with 30 days of candles.
2. Re-run `tools/fee_geometry_model.py` after param change: fee/move
   ≤ 25% on ETH's full archive at the chosen TP.
3. ≥ 30 closed trades per strategy×regime on demo with positive net
   expectancy before any real-money reconsideration (Phase 10 gate,
   unchanged).

## Amendment (2026-10-03): the wall is maker-aware, and still defaults off

The wall above prices a taker/taker round trip. That was correct when every
entry was a market order, and it stopped being correct once
`decision/risk/maker_entry.py` began resting entries post-only.

**The floor is now a function of the entry leg**, via
`decision/risk/fee_wall.py`:

| entry leg | round trip | floor |
|---|---|---|
| taker (legacy, default) | 2 × taker | 0.4720% |
| maker entry | maker + taker | **0.3304%** |
| post-only rest, filled with prob `p` | `p·maker + (1−p)·taker + taker` | `p=0.5` 0.4012%, `p=0.7` 0.3729%, `p=1` 0.3304% |

The exit leg stays taker in every row, because a stop and a target are both
marketable. The `2 × maker` figure (0.1888%) is wrong and must not be used:
it prices the exit as a maker fill that never happens.

Critically, **a rest is priced at the expected rate, not at p=1**. Under
take-if-crossed, a rest the market crosses is cancelled and taken at taker.
Admitting geometry on a guaranteed-maker floor admits trades that can pay
0.357 of risk against a 0.25 budget — the wall inverts rather than relaxes.

**Nothing is on by default.** `AEGIS_MAKER_FILL_PROBABILITY` unset means the
taker floor, byte-identical stops, and every backtest export already on disk
still describes the shipped system. Backtests are excluded regardless of the
env var: `backtesting/cost_model.py` owns fills per trade.

Measured effect on real candidates (269 across 4 symbols x 2 modes): at
p=0.70 the maker floor admits **+42** extra trades, each needing between
**42.2% and 66.1%** of its rests to fill before it pays for itself; at
p=1.00 it admits +66, each needing **93.8–98.3%**. Those counts are one
run, not a fixed property — the roster gates read live config, so the
population moves as configuration changes. That fill rate is unmeasured,
which is why the floor stays off. Full method and the
`required_fill_probability()` inverse are in `MAKER_ENTRY_EXPERIMENT.md`.

## Data-collection mode (2026-10-03) — the wall stands down on purpose

The project's motto is to **collect trade data so the model can learn to
decide**. That is not the same goal as maximising net P&L, and the two
disagree: every profitability gate above is a trade counter. The fee wall
refuses stops narrower than 0.472%; the geometry clamp widens every stop to
at least 0.48% so the fee can be paid (0.48% is the wall's own floor at
Delta's list tier, rounded UP to 0.01% — it is derived from
`fee_wall.min_stop_fraction()`, not a second literal, so the clamp tracks
the fee tier). Both encode "will this trade clear
its own costs", which is the wrong question when the trade is worth taking
for its label rather than its pnl.

`AEGIS_COLLECTION_MODE=1` (`decision/collection_mode.py`) stands the
economic gates down:

| REMOVED | KEPT |
|---|---|
| fee wall (stop floor → 0) | roster enablement |
| TP-distance floor (0.0045) | per-strategy confidence floors |
| geometry stop clamp (`min_stop_fraction=0.0`) | regime alignment + multiplier |
| | ML / evidence / decay dampeners |

The gates that remain are the ones asking whether the setup looks like
*anything* — which is exactly what the labels are meant to teach the model.
Removing those too would not collect better data, it would collect noise the
model then has to spend capacity learning to ignore.

**Measured effect** (real strategies over the real archive, 4 symbols x 2
modes): candidates surviving the economic gates 9 → 34, a **3.8x** uplift.

### Why relaxing a gate is not the same as believing the trade

Collection trades are chosen *because* they ignore the economics.
`decision/regime_evidence.py` (`data/learning/evidence.json`) and
`decision/decay_gate.py` (`decay_report.json`) damp live candidates using
closed-trade outcomes, so feeding them these trades would teach the engine
that the trades it should refuse are the ones worth taking. The failure
would be silent — nothing errors, the numbers just degrade for reasons
nobody can point at.

Every collection trade is therefore stamped `collection_mode:
data_collection` and excluded **inside the consumer** —
`learning/evidence.py:build_evidence` and
`learning/decay_monitor.py:check_records` — not at the loader. A loader
filter is one new caller away from being bypassed (there are five callers of
`build_evidence` in this repo plus the backtest launchers); a consumer
filter cannot be forgotten without editing the thing it protects.

Backtests are excluded regardless of the env var: they own their own cost
model, and a flag that silently rewrote past results would make every stored
export a claim about a configuration that no longer exists.

### OPEN: collection data and the ML training frame (decided by the operator)

`LearningDatabase.load_all()` feeds **six** consumers, and only two are
protected by the filter above:

| consumer | what it computes | protected? |
|---|---|---|
| `build_evidence` | per-cell expectancy → `regime_evidence` dampener | **yes** |
| `check_records` | cell decay → `decay_gate` dampener | **yes** |
| `build_memory` | nightly memory | no |
| `build_frame` | **the ML training frame** | no |
| `build_posteriors` | bayesian cells | no |
| `group_recommendations` | recommendations | no |

**`build_frame` is the one that needs a decision, and it is deliberately
not made here.** It trains on `labels["pnl"]` — net P&L **including fees**.
Collection trades are taken precisely because they waive the fee wall, so
their P&L is depressed by a cost they were never meant to carry. Training
on it does not merely add noise; it teaches the model to avoid setups that
are perfectly good and were only traded for their label. The model would
become confidently wrong in a specific, self-reinforcing way.

Three defensible answers, and they are not equivalent:

1. **Keep them out of the frame** (today's behaviour). Cleanest labels,
   smallest dataset. Correct while the model is still early.
2. **Include them, labelled on R-multiple or fee-free P&L** rather than net
   P&L. Highest coverage *and* correct labels, because the outcome being
   predicted ("did this setup reach its target before its stop") is
   fee-independent by construction. This is the option that actually
   serves the motto — it needs `build_frame` to branch on the
   `collection_mode` tag and select the label accordingly.
3. **Include them on net P&L.** Do not do this. It converts a coverage
   problem into a label-noise problem and the resulting model is worse
   than the one you started with.

Until this is chosen, collection mode is safe to run (the two dampeners
are protected) but its output is **not yet wired into the trainer**.
