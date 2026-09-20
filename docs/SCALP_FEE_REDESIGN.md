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
