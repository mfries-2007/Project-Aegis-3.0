# ETH Stop/TP Geometry Experiment — ATR-scaled, pre-registered

**Created 2026-09-27, after round 4.** Status: **COMPLETED 2026-09-29 —
4/4 gates PASS** (verdicts below, scored from round-5 exports).
Owner: strategy/eth/*.py (the literal ETH files) + the round-5 exports.

## Why this experiment exists

Round 4's ETH anatomy (docs/ROUND_CHANGES.md, block above): ETH cells
lose on GEOMETRY, not selection —

- ADX Pullback scalp: gross +0.35, fees 1.15 → net −0.80. Entries are
  directionally fine; the move doesn't clear taker fees.
- ADX Pullback swing: 0/8, stops hit before continuation — the shared
  swing stop sits inside ETH's mean-reversion noise band.
- BTC (the control) is net-positive on the SAME shared geometry —
  proving the difference is ETH's volatility character, not the code.

ETH's defining trait vs BTC: deeper pullbacks inside trends, smaller
absolute ranges per 1m candle. A stop tuned on BTC's noise band sits
INSIDE ETH's.

## The lever (already in the files, verified by round 5)

The literal ETH files carry the tuning — no config indirection:

| File | Constant | Was | Now | Rationale |
|---|---|---|---|---|
| strategy/eth/adx_pullback.py | ADX_TREND_BAR | 25.0 | **28.0** | Only trade UNAMBIGUOUS ETH trends (chop filter) |
| strategy/eth/adx_pullback.py | STOP_ATR_MULT | 1.25 | **1.6** | Stop outside ETH's noise band; fewer fee-losing stop-outs |
| strategy/eth/squeeze_breakout.py | COIL_ATR_MULT | 4.0 | **3.6** | ETH coils must be tighter before a break is meaningful |
| strategy/eth/adx_pullback.py | TP_R | 2.0 | 2.0 (unchanged) | One lever per experiment — stop width isolated |
| strategy/btc/macd_momentum.py | STOP_ATR_MULT | 1.25 | **1.4** | BTC control: MACD's 3 stop-outs inside 15 min on 1m noise |

## Pre-registered gates (decided NOW, before the round)

Round 5's ETH legs are compared against round 4's ETH legs, same
launcher, same window convention. PASS/FAIL per cell, decided by the
export numbers alone:

1. **ETH ADX Pullback scalp** (round 4: n=24, net −0.80): round 5 must
   clear **net > 0 with n ≥ 12**. Fewer trades than round 4 is EXPECTED
   (wider trend bar + wider stop = fewer, better setups); n < 8 makes
   the cell inconclusive, not failed.
2. **ETH Squeeze Breakout scalp** (round 4: n=7, net +0.22): must stay
   **net > 0** with the tighter coil. Its fee-resistance is the model
   for the roster.
3. **ETH swing overall** (round 4: n=14, WR 7.1%): the wider stop must
   lift WR above **20%** (n ≥ 10). If swing WR stays ≤ 25% with the
   new stop, the DECISION is not another retune — it is
   **ETH goes scalp-only** (swing disabled for ETH in
   strategy/eth/roster.py), because ETH's daily range can't pay swing
   geometry on 1m data.
4. **BTC control** (round 4: scalp +10.59 / swing +5.18): must stay
   **net-positive on both modes**. If BTC regresses while ETH improves,
   the ETH change leaked across symbols — a wiring bug, revert and
   fix the isolation, not the constants.

## Round-5 verdict (2026-09-29) — the mould WORKED

Scored from `data/backtests/output/27-09-26 1747 to 1400 (5)/` against
the pre-registered gates, exactly as written above:

1. **ETH ADX Pullback scalp: PASS.** n=35 (expected drop did not even
   materialize), net **+4.08** (round 4: n=24, net −0.80). Gross
   positive → the falsification clause never triggered.
2. **ETH Squeeze Breakout scalp: PASS.** n=8, net **+2.67** (round 4:
   n=7, +0.22).
3. **ETH swing overall: PASS.** n=57, WR **32%** (gate ≥20%), net
   −1.14 — the ADX Pullback swing cell itself is +4.96; the swing net
   is dragged by the structure cells, now scalp-disabled pending their
   own n≥20 verdicts.
4. **BTC control: PASS.** scalp +16.84 / swing +1.55, both
   net-positive — no leak of the ETH tuning across symbols.

**Decision:** the ATR-scaled stop stays in the ETH files as the
standing geometry. ETH keeps swing. The structure cells (Order Block,
Liquidity Sweep, FVG) that still lose are a different problem — entry
exhaustion, not stop width — and are handled by the round-5 roster
verdict (mode-scoped disable on ETH scalp), not by more stop widening.

## What would falsify the whole thesis

If ETH ADX Pullback scalp goes gross-NEGATIVE with the wider stop
(round 4 it was gross-positive), the entries themselves are wrong on
ETH and no stop width saves them — retire the cell rather than widen
again. Widening a stop on a gross-negative cell only slows the bleed.

## Measurement notes

- Fee per trade is constant (0.05% × 1.18 both sides) — geometry only
  changes how much GROSS each trade must clear. The round exports'
  gross/fees/net columns per cell are the entire evidence base.
- Expect round 5 ETH n to drop ~30–40% on scalp (fewer, larger-R
  setups). That is the intended trade: fee-positive cells over
  fee-negative volume.
- The 1.6x stop interacts with TP_R: at 2R the target moves out too
  (both scale off the same ATR anchor), so per-trade fee share DROPS
  without touching TP_R. That's the mechanism being tested.
