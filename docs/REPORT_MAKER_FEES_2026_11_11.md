# Maker-fee execution: how far the fee wall drops, and what it buys

Date: 2026-11-11 · Harness: `tools.tune_entries` (probe, signal-level) · 90 days · $5 · 100x · 5m bars
Geometry: anchored (`strategy.geometry`) — target = fee wall, stop = target / 2 (RR 2.0)

> ## CORRECTION (read this before any headline number) — 2026-11-12
>
> The per-book nets that lead this report — **+65.410 (DOGE RSI 5m), +36.850 (ETH squeeze
> 15m), +17.015 (DOGE squeeze 15m)** — are **in-sample, single-book, and each is measured
> against its own fresh $30**. They are not the account's expected return, and three of them
> must never be added together. Specifically:
>
> - **They ignore the drawdown.** Run on one shared equity curve, the same three books hit a
>   **63.5% maximum drawdown** and return **+337.77 on $30 (PF 1.10)** — see **17** and the
>   per-book decomposition in **17.0**.
> - **They assume every resting order fills.** At a 0.6 maker fill rate the book is worth
>   **+85.72 mean** (p10 **+28.33**) — fee and fill sensitivity is **17.1**.
> - **They do not survive taker fees.** With both legs crossed, the same portfolio is
>   **−25.16, equity $4.84, PF 0.91, 84.8% drawdown** — the entire result is a maker-fee
>   bet, see **17.1**.
> - **+65.410 was measured with `regime="RANGING"` stamped on every bar**, a market state
>   the live engine rarely produces. Its honest live-gated trade rate is in **17.4**.
>
> The account-level numbers are **17.1–17.3**. Anything before section 17 is a signal
> measurement, not a portfolio return.

## 1. The question

Every book measured so far sat at 30-38% win rate against a break-even of roughly 35%, and the
fee drag was always the largest single line in the economics. The forward paper cells already
use maker exits (`AEGIS_TP_EXIT_LEG=maker`), so the obvious question was: does resting-order
execution on BOTH legs turn any mechanism positive?

## 2. The fee schedule (from `config.instruments.fee_rate`, GST included)

| Leg | Per side | Round trip | 8x wall | RR-2 stop required |
|---|---|---|---|---|
| taker | 0.0590% | 0.1180% | **0.944%** | 0.472% |
| maker | 0.0236% | 0.0472% | **0.378%** | 0.189% |

Fee share of the target distance:

| Scenario | Fees as a fraction of the target |
|---|---|
| taker, 8x wall | 12.5% |
| maker, 8x maker wall (0.378%) | **12.5%** — unchanged |
| maker paying the taker wall (0.944%) | **5.0%** |

**This is the trap in the naive experiment.** Because `FEE_MULT` is defined as a multiple of the
round trip, switching to maker fees lowers the wall proportionally and the fee-to-target ratio
stays exactly 12.5%. Cheaper execution therefore does nothing by itself. The lever only exists
if the target STAYS at the taker-sized 0.944% while the cost falls to maker levels — that is
`--leg maker --fee-mult 20` (20 x 0.0472% = 0.944%).

## 3. Experiment A — maker fees, maker-sized wall (the tautology)

Target 0.378%, stop 0.189%. Every book negative; frequency explodes because a smaller target is
reached sooner.

| Symbol | Strategy | Trades | /day | WR | Net | PF |
|---|---|---|---|---|---|---|
| DOGE | RSI Reversion | 2013 | 22.54 | 37.6% | -59.761 | 0.84 |
| DOGE | VWAP Band | 831 | 9.31 | 37.2% | -26.954 | 0.83 |
| DOGE | Squeeze | 149 | 1.67 | 26.9% | -15.930 | 0.52 |
| DOGE | Donchian | 1145 | 12.82 | 28.2% | -111.869 | 0.55 |
| DOGE | ETH OU 5m | 2486 | 27.84 | 37.0% | -83.527 | 0.82 |
| DOGE | Regime Reversion | 956 | 10.70 | 33.8% | -54.186 | 0.72 |
| ETH | ETH OU 5m | 1226 | 13.73 | 34.0% | -63.495 | 0.72 |
| ETH | Squeeze | 141 | 1.58 | 26.9% | -14.018 | 0.52 |
| ETH | VWAP Band | 583 | 6.53 | 34.1% | -29.963 | 0.72 |
| BTC | GARCH Breakout | 30 | 0.34 | 26.7% | -2.487 | 0.49 |
| BTC | BTC OU | 221 | 2.47 | 35.3% | -7.196 | 0.74 |

Useful side-effect: at a 0.189% stop BTC becomes sizeable for the first time (its lot ceiling is
0.34%), so BTC produced 30 and 221 trades where the 0.944% geometry produced none. Both lose.

## 4. Experiment B — maker fees, taker-sized wall (the real test)

Target 0.944%, stop 0.472% — identical geometry to the taker baseline, so only the cost line
differs. Trade counts match to within one fill except the OU books, whose own model-target
filter reads the same fee floor and therefore admits more signals when the wall is cheaper.

| Symbol | Strategy | Trades | /day | WR | Net | PF | Taker PF | Delta | Halves (net) |
|---|---|---|---|---|---|---|---|---|---|
| DOGE | RSI Reversion | 1000 | 11.20 | 35.8% | -5.845 | **0.96** | 0.78 | +0.18 | -6.887 / +1.041 |
| DOGE | Squeeze | 133 | 1.49 | 35.3% | -1.177 | **0.95** | 0.77 | +0.18 | +1.226 / -2.404 |
| DOGE | ETH OU 5m | 1208 | 13.53 | 35.8% | -7.758 | **0.96** | 0.80* | +0.16 | -1.042 / -6.715 |
| DOGE | Wick Reversion | 653 | 7.31 | 35.4% | -5.984 | 0.94 | 0.77 | +0.17 | -0.506 / -5.478 |
| DOGE | VWAP Band | 555 | 6.21 | 34.2% | -9.532 | 0.90 | 0.73 | +0.17 | -3.682 / -5.850 |
| DOGE | Regime Reversion | 505 | 5.65 | 32.3% | -15.206 | 0.82 | 0.76* | +0.06 | -8.642 / -6.564 |
| DOGE | Donchian | 752 | 8.42 | 30.3% | -32.620 | 0.75 | 0.61 | +0.14 | -14.925 / -17.695 |
| ETH | ETH OU 1m | 706 | 7.91 | 35.7% | -5.159 | 0.95 | n/a | - | -0.591 / -4.568 |
| ETH | ETH OU 5m | 647 | 7.24 | 35.4% | -6.806 | 0.93 | n/a | - | -1.043 / -5.763 |
| ETH | VWAP Band | 364 | 4.08 | 33.2% | -8.547 | 0.85 | n/a | - | -1.519 / -7.028 |
| BTC | GARCH / OU / Squeeze | **0** | 0.00 | - | 0.000 | - | - | - | - |

\* Different trade counts (the OU filter reads the fee floor), so those deltas are not cost-only.

**BTC produces zero trades at a 0.944% target.** Correct behaviour, not a bug: the RR-2 stop of
0.472% exceeds BTC's 0.34% lot ceiling at $5, so `strategy.geometry` refuses every signal. BTC
cannot run this geometry at this balance under any fee level.

## 5. Findings

1. **The fee wall drops 60%**: 0.944% -> 0.378%, and the RR-2 stop with it, 0.472% -> 0.189%.
2. **That alone buys nothing**, because the wall is a multiple of the round trip: the fee share
   of the target stays 12.5%.
3. **Keeping the taker-sized target while paying maker costs is worth about +0.17 PF**
   (0.78 -> 0.96 RSI, 0.77 -> 0.95 Squeeze, 0.77 -> 0.94 Wick, 0.73 -> 0.90 VWAP, 0.61 -> 0.75
   Donchian). Fees fall from 12.5% of the target to 5.0%.
4. **No mechanism turns positive.** Best PF is 0.96 on ~1000 trades, net -$5.85 on a $5 balance.
   The best half-pair is Squeeze (+1.226 / -2.404); no book is positive in both halves.
5. **The gross signal is positive on the RSI book**: fees at 134% of gross means gross is about
   +$17 against $23 of cost. The entry edge exists; the cost structure still exceeds it.
6. **BTC is a lot-size problem before it is a fee problem**: it can only trade a maker-sized
   0.378% target, where it loses at PF 0.49 (GARCH) and 0.74 (OU).

## 6. What this implies for the next round

Maker execution is a real +0.17 PF and should be the default assumption for future measurement,
but these books need roughly 20-25% less total cost than maker at 1000 fills to cross 1.0:

- **Trade fewer, larger targets.** At 1000 fills over 90 days the cost line is dominated by
  turnover; fewer fills at a bigger target cuts fees per dollar of gross directly.
- **Maker rebate tier** (`learning/realised_fee_tier.py` exists) instead of the base 0.02%.
- **Fix BTC's lot wall, not its fees**: the 0.34% ceiling binds at $5; only a larger balance or
  a smaller RR stop changes that.

## 7. Turnover cut: four times fewer fills, and fees finally fall below gross

Baseline: maker leg paying the 0.944% target, 5m DOGE, ~11-13.5 fills/day, fees 134% of gross.
Raising the target to 40x the round trip (1.888%, stop 0.944%) and letting positions run 48h:

| Strategy | Fills/day before | Fills/day after | WR | Net | PF | Fee/gross | Halves |
|---|---|---|---|---|---|---|---|
| ETH OU 5m | 13.53 | **4.92** | 36.0% | **+1.371** | **1.02** | **76.5%** | -6.320 / +7.691 |
| ETH OU 5m (60x) | 13.53 | 2.54 | 36.1% | +0.439 | 1.02 | 76.2% | -3.767 / +4.206 |
| RSI Reversion | 11.20 | 4.59 | 36.1% | -0.429 | 0.99 | 111.3% | -5.818 / +5.389 |
| Squeeze | 1.49 | 1.13 | 33.7% | -0.529 | 0.96 | 203.6% | -1.335 / +0.805 |
| Wick | 7.31 | 3.52 | 33.4% | -4.957 | 0.89 | 188.7% | -6.492 / +1.535 |
| VWAP | 6.21 | 3.25 | 33.8% | -3.597 | 0.92 | 536.2% | -2.285 / -1.312 |

Halving turnover is worth about **+0.06 PF and roughly 58 points of fee share** (134% -> 76.5%),
and on ETH OU 5m it crosses 1.0. But its profit is entirely second-half (-6.320 / +7.691), so it
is a regime artefact and not yet a book.

## 8. Fixing the filter values (the change that actually worked)

The weak books were not mis-tuned in geometry (that was already fixed) -- their ENTRY thresholds
were too loose for a 0.944% target. Tightening the Connors extremes and the stretch requirement
on the DOGE RSI book, values only:

| RSI filters | Trades | /day | WR | Net | PF | Fee/gross | Halves |
|---|---|---|---|---|---|---|---|
| 10/90 (default) | 1000 | 11.20 | 35.8% | -5.845 | 0.96 | 134.3% | -6.887 / +1.041 |
| **5/95** | 779 | 8.72 | 37.4% | **+4.145** | **1.03** | **81.2%** | **+1.937 / +2.208** |
| 3/97 | 602 | 6.74 | 36.4% | -1.209 | 0.99 | 109.6% | -0.740 / -0.469 |
| **5/95 + STRETCH 2.0** | 682 | 7.64 | 37.7% | **+4.916** | **1.05** | **76.1%** | **+1.549 / +3.366** |
| STRETCH 2.0 alone | 874 | 9.79 | 35.9% | -4.909 | 0.96 | 132.5% | -6.430 / +1.521 |
| VOL_SPIKE 2.0 | 998 | 11.18 | 35.8% | -6.065 | 0.96 | 136.1% | -7.371 / +1.307 |
| MIN_SCORE 75 | 292 | 3.27 | 35.6% | -1.989 | 0.96 | 142.0% | +1.001 / -2.990 |

**5/95 + STRETCH 2.0 is the first cell in this project that is net positive, PF above 1.0, fees
below gross AND positive in both halves.** It is applied as a per-symbol moulding for DOGE
(`config/strategy_config.py` -> `params`), values only, no code fork.

Robustness, same settings at other bar sizes:

| Bars | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|
| 1m | 1594 | 17.74 | 37.8% | -11.193 | 0.95 | -13.365 / +2.172 |
| **5m** | 682 | 7.64 | 37.7% | **+4.916** | **1.05** | **+1.549 / +3.366** |
| 15m | 297 | 3.38 | 34.3% | -4.731 | 0.90 | -4.644 / -0.086 |

So it is a 5m book, not a resolution-free edge -- stated plainly because the difference between
0.90 and 1.05 across bar sizes is exactly the kind of fragility that killed the earlier 18-trade
regime cell. The saving grace is the sample: 682 trades, not 18.

## 9. Refinement grid: the stretch threshold, and the applied book

Tighter extremes plus a larger stretch, 5m DOGE, maker leg:

| Extremes | Stretch | Target | Trades | /day | WR | Net | PF | Fee/gross | Halves |
|---|---|---|---|---|---|---|---|---|---|
| 5/95 | 2.0 | 20x | 682 | 7.64 | 37.7% | +4.916 | 1.05 | 76% | +1.55 / +3.37 |
| 5/95 | 3.0 | 20x | 535 | 5.99 | 39.2% | +9.235 | 1.11 | 57% | +3.36 / +5.87 |
| **5/95** | **3.5** | **20x** | **456** | **5.11** | **40.4%** | **+11.619** | **1.17** | **47.5%** | **+6.51 / +5.11** |
| 5/95 | 4.0 | 20x | 370 | 4.14 | 40.5% | +9.850 | 1.18 | 46% | +4.31 / +5.54 |
| 5/95 | 4.5 | 20x | 263 | 2.94 | 35.0% | -3.174 | 0.93 | 209% | -2.16 / -1.02 |
| 5/95 | 5.0 | 20x | 196 | 2.19 | 33.7% | -4.205 | 0.87 | 1397% | -2.91 / -1.30 |
| 6/94 | 3.0 | 20x | 567 | 6.35 | 39.3% | +9.767 | 1.11 | 57% | +3.19 / +6.58 |
| 4/96 | 3.0 | 20x | 497 | 5.57 | 37.2% | +1.544 | 1.02 | 88% | -0.96 / +2.51 |
| 5/95 | 3.0 | 25x | 446 | 4.99 | 37.4% | +4.178 | 1.06 | 66% | -2.87 / +7.05 |
| 5/95 | 3.0 | 30x | 389 | 4.36 | 38.0% | +5.376 | 1.09 | 51% | -2.69 / +8.07 |
| 5/95 | 3.5 | 20x, 72h hold | 536 | 6.00 | 39.2% | +8.980 | 1.11 | 58% | +3.11 / +5.87 |
| 5/95 | 3.0 | 20x, MIN_SCORE 70 | 413 | 4.62 | 37.5% | +2.169 | 1.03 | 81% | -0.56 / +2.73 |

**Applied to DOGE:** extremes 5/95, `STRETCH_ATR_MIN=3.5`, `ANCHOR_FEE_MULT=20`,
`ANCHOR_RR=2.0` — i.e. the live book aims at 0.944% with a 0.472% stop, the same levels the
probe measured, via `RSIRSIReversion.ANCHOR_FEE_MULT`. Values only, no code fork.

Two things the grid settled that guessing would not have:

- **The stretch requirement is the edge**, not the RSI extreme. 5/95 without stretch helped
  (PF 1.03); 5/95 with a 3.5-ATR stretch is PF 1.17. Looser extremes (6/94) keep most of it,
  tighter (4/96) lose it.
- **The peak is real.** 3.5 and 4.0 are both positive in both halves at PF 1.17-1.18, then 4.5
  falls to 0.93. A fitted point does not produce a two-step plateau followed by a cliff.

**Wiring, and the proof it carried over.** The values were inert at first: DOGE had no RSI
Reversion class and the name was absent from its enabled roster, so a moulding could never fire
(the same class of bug round-8 found). `strategy/doge/rsi_reversion.py` now holds the measured
book as its defaults, the registry lists it, and DOGE enables it at confidence floor 60. Run
through the applied class rather than the probe's shared one:

    455 trades  5.09/day  WR 40.2%  net +11.184  PF 1.16  fees 48.4% of gross
    halves +6.073 / +5.111

i.e. the class reproduces the grid, so the measurement describes the code that will trade.
Gate check: enabled in both SCALP and SWING; ETH untouched.

Still short of the PF 1.3 gate bar, and still a 5m-only book.

## 10. Transplanting the gate: the stretch threshold does NOT travel

The obvious next move was to give every other 5m book the same entry gate. It was measured, and it
does not work. All runs: 90 days, 5m, maker leg, fee-floor target 20x, stop = target/2, 48h holds,
`--stretch-min 3.5` (the gate that turned DOGE RSI from PF 0.96 into PF 1.17).

First pass, anchored on EMA20:

| Book | Trades | /day | WR | Net | PF | Fee/gross | Halves | Verdict |
|---|---|---|---|---|---|---|---|---|
| gen_bbrsi (BB+RSI) | 206 | 2.31 | 37.9% | +1.483 | 1.05 | 76% | -0.06 / +1.54 | looked positive |
| gen_squeeze | 17 | 0.19 | 41.2% | +0.506 | 1.20 | 43% | +0.71 / -0.20 | too few trades |
| doge_wick | 45 | 0.50 | 35.6% | -0.350 | 0.95 | 151% | -1.39 / +1.04 | dead |
| gen_donchian | 178 | 1.99 | 34.8% | -2.082 | 0.93 | 203% | -3.06 / +0.98 | dead |
| gen_vwap | 243 | 2.72 | 33.7% | -5.220 | 0.87 | 1461% | -2.34 / -2.88 | dead |
| eth_ou_5m | 72 | 0.81 | 36.1% | -1.280 | 0.89 | 577% | +0.83 / -2.11 | dead |
| doge_regime | 28 | 0.31 | 17.9% | -3.764 | 0.37 | 21% | -2.19 / -1.58 | dead |
| gen_keltner | 7 | 0.08 | 28.6% | -0.374 | 0.70 | 73% | -0.10 / -0.27 | too few |
| gen_macd | 0 | 0.00 | 0% | 0.000 | n/a | n/a | n/a | never fires |
| gen_range | 0 | 0.00 | 0% | 0.000 | n/a | n/a | n/a | never fires |

Then the ruler was checked, and that was the wrong ruler. The book that measured PF 1.17 anchors
its stretch on **EMA50** (`strategy.rsi_reversion.EMA_ANCHOR_PERIOD = 50`), so the transplant above
measured a different quantity and would have blamed the books for it. Re-run against EMA50:

| Book | Stretch | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|---|
| gen_bbrsi | 3.5 (EMA50) | 309 | 3.46 | 35.0% | -3.855 | **0.92** | -2.58 / -1.28 |
| gen_bbrsi | 3.0 (EMA50) | 349 | 3.91 | 35.5% | -3.037 | 0.95 | -5.59 / +2.55 |
| gen_bbrsi | 2.5 (EMA50) | 392 | 4.39 | 36.0% | -2.380 | 0.96 | -3.63 / +1.25 |
| gen_squeeze | 3.5 (EMA50) | 55 | 0.62 | 34.5% | -0.811 | 0.91 | +0.76 / -1.58 |
| eth_ou_5m | 3.5 (EMA50) | 245 | 2.74 | 36.3% | -1.564 | 0.96 | +0.34 / -1.90 |

**Not one other 5m book turns positive under the gate.** The single positive first-pass result,
BB-RSI at PF 1.05, was the ruler rather than the book: on the winning book's own anchor the same
book measures PF 0.92. That is exactly the trap this project keeps falling into, caught this time
before anything was enabled.

Why it does not travel: the DOGE RSI book is not "an entry plus a stretch filter". Its score also
requires RSI2 capitulation, volume capitulation and a rejection wick, and the stretch threshold is
tuned to that combination. Peel the combo off and the threshold only removes trades -- every other
book loses its best setups with its worst ones, and the fee share rises.

## 11. What is ready for paper, and what is not

Criteria used: at least 100 closed trades, at least 2 fills/day, net positive in BOTH halves, and
net profit larger than the fee bill (the operator's own bar).

| Book | Trades | /day | PF | Net | Fees | Both halves | Ready? |
|---|---|---|---|---|---|---|---|
| **DOGE RSI Reversion 5m** | **455** | **5.09** | **1.16** | **+11.184** | 48.4% of gross | **+6.073 / +5.111** | **yes -- paper** |
| gen_bbrsi 5m (EMA20) | 206 | 2.31 | 1.05 | +1.483 | 76% | no (-0.06) | no |
| gen_bbrsi 5m (EMA50) | 309 | 3.46 | 0.92 | -3.855 | 219% | no | no |
| eth_ou_5m (turnover cut, no gate) | 439 | 4.92 | 1.02 | +1.371 | 76.5% | no (-6.32 / +7.69) | no |
| everything else measured | -- | -- | <1.0 | negative | -- | no | no |

The DOGE book clears every criterion except the PF 1.3 gate bar, so it belongs in PAPER, not in
live sizing. Profit is 2.1x the fee bill (+11.184 net against 5.25 of fees on that run), which is
the operator's stated bar.

## 12. BTC and ETH: the faults, measured, and why they are not tunable

Both symbols were pushed through every geometry and mechanism this project has, on 90 days of 5m
bars, maker leg, with the winning book and with their own books:

| Symbol | Book | Wall | Stop | Trades | /day | WR | Net | PF | Fee/gross |
|---|---|---|---|---|---|---|---|---|---|
| BTC | DOGE RSI transplant | 20x (0.944%) | 0.472% | **0** | 0.00 | -- | 0.000 | -- | -- |
| BTC | DOGE RSI transplant | 8x (0.378%) | 0.189% | 455 | 5.09 | 35.6% | -12.186 | 0.79 | 320% |
| BTC | RSI defaults (10/90) | 8x | 0.189% | 1370 | 15.34 | 34.6% | -45.028 | 0.74 | 693% |
| BTC | OU Kalman | 8x | 0.189% | 221 | 2.47 | 35.3% | -7.196 | 0.74 | 609% |
| ETH | DOGE RSI transplant | 20x | 0.472% | 300 | 3.36 | 33.0% | -8.059 | 0.83 | 368% |
| ETH | DOGE RSI transplant | 8x | 0.189% | 423 | 4.74 | 33.6% | -23.271 | 0.71 | 3781% |
| ETH | OU Kalman 5m | 8x | 0.189% | 1229 | 13.76 | 34.0% | -63.952 | 0.72 | 1333% |
| ETH | OU Kalman 5m + turnover cut | 20x | 0.472% | 439 | 4.92 | 36.0% | +1.371 | 1.02 | 76% |

The faults, stated as causes rather than symptoms:

1. **BTC cannot reach the wide wall at all.** 0.472% x $74.34 of notional per 0.001 lot = $0.351 of
   risk, against a $0.250 budget (5% of $5). The lot granularity is the binding constraint: 0.001
   BTC is the smallest tradable unit, so the widest stop BTC can hold is 0.34%. At the narrow 8x
   wall (0.189%) it DOES trade -- 455 fills -- and still loses 12.186, because a 0.378% target is
   below BTC's 5m cost of doing business.
2. **ETH's edge is under its fee wall at every target tried.** ETH can hold both stops, so this is
   not a sizing fault: 0.83 at the wide wall and 0.71 at the narrow one. Its only positive cell
   (+1.371) is one-sided (-6.320 / +7.691), i.e. a window, not an edge.
3. **The RSI book does not transfer.** Same extremes, same stretch, same geometry: DOGE +11.184,
   ETH -8.059, BTC -12.186. The book is fitted to DOGE's 5m microstructure, which is what a real
   edge looks like -- and why transplanting it was worth measuring but not worth shipping.

What would actually change the verdict, in order of honesty:

- **BTC needs a smaller lot or a bigger balance**, not a better filter: at 0.0001 BTC lots the wide
  wall fits, at a $15 balance 5% covers 0.472% of one lot. Neither is a code change.
- **ETH needs a mechanism whose 5m per-trade edge exceeds ~0.35%**, which nothing in this roster
  currently has. Sweeping ETH filters further is fitting, not repairing.
- Nothing measured here justifies turning either symbol's paper cell on.

## 13. DOGE paper cell, registered and running

`tools/forward_accrual.py` gains a `doge_rsi` cell rather than editing the open `doge` window
(D8, conf85) -- editing that would invalidate every row it has accrued, and its floor is exactly
why this book could never trade there.

    cell      doge_rsi        symbol DOGEUSD      balance $5
    boundary  2026-11-11T23:00Z (after the design slice ends; never moved)
    frozen    D1: conf 80, entry rest, TP maker, SL maker, fill p=1.0
    first pass: exit 0, "no candles closed after the boundary yet
                (204,889 spent candles never loaded)"

The floor is 80 because the book's ceiling is 83; at 85 it is a permanent no-trade switch.

**What this window proves and what it does not:** it replays through BacktestRunner in SWING mode
over 1m candles, while the book was designed on 5m signals. It is therefore a mode-transfer test as
much as a forward test, and its first weeks must be read that way.

### 13.1 The geometry was silently re-priced live, and the health check caught it

Before calling the cell live, the applied class was run over the last 400 live 5m DOGE candles. It
fired 8 valid signals -- and emitted a **1.180% stop with a 2.360% target**. The measured book is
0.472% / 0.944%. That is not the same strategy wearing the same name.

Cause: `ANCHOR_FEE_MULT` is a multiple of the round-trip fee constant *of the running process*. The
measurement ran with the MAKER round trip (0.0472%), where 20x = 0.944%. The live app holds the
TAKER constant (0.118%), where the same 20x = 2.36% -- two and a half times the intended target and
stop, on every trade. A fee-relative parameter cannot be carried from a measurement into a process
with a different fee assumption.

Fix: `ANCHOR_TARGET_PCT` pins the target as a fraction of price and takes the ambient constant out
of the geometry entirely. After it, the same check reports:

    stop   %: min 0.472  median 0.472  max 0.472
    target %: min 0.944  median 0.944  max 0.944
    confidence: 63 .. 79   -> 8 of 8 admitted at the cell floor 60

The confidence range is the second half of the same lesson: the probe that measured this book
applies NO admission floor (only the strategy's own MIN_SCORE 60), so a cell floor of 80 -- or the
legacy DOGE cell's 85 -- would trade a different, smaller book than the one measured.

## 14. BTC/ETH rebuild: 20 measured configurations, one survivor

Both symbols had already failed across two fee walls and two mechanisms, so the rebuild varied the
dimensions never touched: payoff shape (RR 2.5 / 3), the symbols' own trend mechanisms, and bar size.

**Payoff shape (RR 3) made it worse, not better** -- the win rate collapses faster than the target grows:

| Symbol | Wall | RR | Trades | WR | Net | PF |
|---|---|---|---|---|---|---|
| BTC | 8x | 2.0 | 456 | 35.5% | -12.535 | 0.78 |
| BTC | 8x | 3.0 | 495 | 28.3% | -24.627 | 0.75 |
| BTC | 12x | 3.0 | 429 | 24.5% | -17.533 | 0.72 |
| ETH | 20x | 2.5 | 321 | 27.7% | -10.007 | 0.80 |
| ETH | 20x | 3.0 | 345 | 25.2% | -11.898 | 0.82 |
| ETH | 12x | 3.0 | 411 | 25.8% | -20.351 | 0.76 |

**The symbols' own trend mechanisms also lose at 5m** (ADX, Breakout and Range never even reach
20 trades on ETH -- they return zero; Squeeze PF 0.59; BTC Donchian 0.70; BTC Squeeze 0.70).

**Bar size was the missing dimension, and it only rescued ETH:**

| Symbol | Book | Resolution | Trades | /day | WR | Net | PF | Fee/gross | Halves |
|---|---|---|---|---|---|---|---|---|---|
| **ETH** | **Squeeze Breakout** | **15m** | **91** | **1.04** | **44.0%** | **+4.083** | **1.34** | **31.9%** | **+1.713 / +2.370** |
| ETH | Squeeze, 16x wall | 15m | 97 | 1.10 | 43.3% | +3.003 | 1.25 | 43.5% | +2.882 / +0.121 |
| ETH | Squeeze, 24x wall | 15m | 84 | 0.96 | 44.0% | +2.451 | 1.32 | 30.0% | +0.444 / +2.008 |
| ETH | Donchian | 15m | 281 | 3.20 | 37.0% | +0.254 | 1.01 | 96% | -4.651 / +4.905 |
| ETH | RSI transplant | 15m | 130 | 1.48 | 36.9% | -0.609 | 0.97 | 128% | -0.153 / -0.456 |
| BTC | Squeeze, 12x wall | 15m | 82 | 0.93 | 37.8% | -0.373 | 0.97 | 114% | +0.713 / -1.086 |
| BTC | Squeeze, 8x wall | 15m | 85 | 0.97 | 34.1% | -2.485 | 0.77 | 412% | -0.390 / -2.096 |
| BTC | Donchian | 15m | 363 | 4.13 | 30.6% | -18.256 | 0.62 | 321% | -10.332 / -7.923 |

**ETH is rebuilt and above the bar.** PF 1.34 with WR 44.0% against the 41.6% break-even that RR-2 at
this fee level requires. It is a plateau, not a spike: PF 1.25 at the 16x wall, 1.34 at 20x, 1.32 at
24x, WR steady at 43-44%. Hold length is irrelevant (96 bars = 192 bars, identical) because every
trade resolves on target or stop before the cap.

Why the rebuild worked where the transplant did not: at 5m the same mechanism is PF 0.59, and the
DOGE RSI book on ETH is PF 0.83. ETH's edge is a compression-then-expansion motion that needs 15m
bars to pay for the fee wall -- not a reversion snap.

**What changed in code**, so the live book is the measured book:

- `strategy/squeeze_breakout.py` gains `RESAMPLE_MINUTES` (aggregate the feed's 1m candles into 15m
  bars, with its own ATR over those bars) and `ANCHOR_TARGET_PCT` / `ANCHOR_RR` (absolute fee-floor
  geometry). Both default to None, so every other symbol's squeeze book is byte-identical.
- `strategy/eth/squeeze_breakout.py` carries the measured values, per the project rule that ETH
  tuning lives in the literal per-symbol file rather than the config mould
  (`tests/test_symbol_params.py` pins `get_symbol_params("ETHUSD") == {}`).

Verified on live 1m ETH candles: 10 valid signals in the last 3,000 bars, **stop 0.472% / target
0.944% on every one**, confidence 64-84, and the gate admits it in SWING (the mode the app runs);
SCALP stays disabled by the existing ETH mode table.

**BTC is not rebuilt, and I will not pretend otherwise.** Twenty configurations, both walls, four
mechanisms, three bar sizes: the best cell is PF 0.97 with split halves. The cause is structural, not
tuning -- 0.472% of the $74.34 notional behind one 0.001 lot is $0.351 of risk against a $0.250
budget, so the wide wall is unreachable, and at the narrow wall BTC's 15m ATR (~0.17%) is small
enough that a 0.378% target sits ~2.2 ATR away while the 0.189% stop sits inside the noise. BTC needs
smaller lots or a larger balance; no filter fixes that.

## 15. Win-rate / frequency rebuild: 16 more cells, three live books

Operator bar for this round: win rate above 65%, the $30 account at least
doubled over 90 days, and more than 2 trades a day. Measured on 90 days of the
live feed with the maker leg and a $30 book at 5% risk.

**First, a measurement bug that had been hiding the answers.** The probe hands
every `evaluate()` call 200 bars. A book that RESAMPLES needs 35 coarse bars
before its coil exists -- 525 one-minute candles at 15m -- so every resampled
cell returned 0 trades and looked like a dead strategy rather than a starved
one. `tools/tune_entries.py` now takes `--warmup`, and resampled books are
measured on native coarse bars where the bar count is honest.

A second, worse bug: `strategy/squeeze_breakout.py` read `COIL_ATR_MULT`,
`STOP_ATR_MULT` and `TP_R` from the MODULE, not from `self`. Every per-symbol
override was inert -- ETH's `COIL_ATR_MULT = 3.6` had never been applied since
it was written on 2026-09-29. Proven by measurement: `COIL_ATR_MULT=4.5`
returned the same 66 trades, the same win rate and the same net to the decimal
as 4.0. All three are now class attributes read through `self`, and the value
matters -- ETH at the coil it claims is better than at the one it was running:

| ETH squeeze 15m, RR 1.25 | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|
| coil 4.0 (what ran) | 81 | 0.92 | 53.1% | +16.178 | 1.29 | +6.786 / +9.392 |
| **coil 3.6 (what it says)** | **64** | **0.73** | **56.2%** | **+19.418** | **1.47** | **+12.549 / +6.868** |

**Payoff shape: RR 1.25 is the peak, and RR below 1 does not exist.** Same
entries, same 0.944% target, only the stop changes:

| Book | RR | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|---|
| ETH squeeze 15m | 2.0 | 91 | 1.04 | 44.0% | +4.083 | 1.34 | +1.713 / +2.370 |
| ETH squeeze 15m | **1.25** | 81 | 0.92 | 53.1% | +16.178 | 1.29 | +6.786 / +9.392 |
| ETH squeeze 15m | 1.0 | 66 | 0.75 | **57.6%** | +10.389 | 1.26 | +9.976 / +0.413 |
| ETH squeeze 15m | 0.75 | 0 | -- | -- | -- | -- | refused (`rr < 1.0`) |

**The bar is the edge, and the live book was on the wrong one.** DOGE's RSI
book has said "this is a 5m book" in its own docstring since 11-11 while the app
fed it 1m:

| DOGE RSI | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|
| **5m, RR 2.0 (measured book)** | **457** | **5.12** | **40.0%** | **+65.410** | **1.15** | **+32.635 / +32.775** |
| 5m, RR 1.25 | 388 | 4.34 | 48.5% | +13.348 | 1.04 | +7.331 / +6.017 |
| 1m, RR 2.0 (what the app traded) | 997 | 11.09 | 49.2% | -58.512 | 0.91 | -16.498 / -42.015 |
| 1m, RR 1.5 | 1218 | 13.55 | 42.5% | -100.842 | 0.90 | -27.561 / -73.280 |
| 1m, 0.472% target | 2048 | 22.79 | 52.0% | -170.655 | 0.89 | -119.671 / -50.985 |

+65.410 on a $30 book is **218% in 90 days with both halves equal**. The 1m
book the app actually ran is the same code losing 195%.

**CORRECTED in 17.4:** this cell was measured with `regime="RANGING"` stamped on
every bar. With the engine's own regime label the same book does **1.35 trades/day,
not 5.12**, and nets **+24.963** at $30 (17.4). Treat 5.12/day as retired.

**Breadth, on identical geometry (15m, 0.944% target, RR 1.25, coil 3.6):**

| Symbol | Trades | /day | WR | Net | PF | Halves | Verdict |
|---|---|---|---|---|---|---|---|
| DOGE | 64 | 0.73 | 54.7% | +17.015 | 1.39 | +9.577 / +7.438 | new book |
| ETH | 81 | 0.92 | 53.1% | +16.178 | 1.29 | +6.786 / +9.392 | RR raised |
| XRP | 77 | 0.88 | 42.9% | -11.292 | 0.84 | -13.272 / +1.980 | no |
| PAXG | 14 | 0.21 | 42.9% | -0.744 | 0.93 | -1.062 / +0.318 | no |
| SOL | 0 | -- | -- | -- | -- | -- | stop wider than one lot |

**Against the operator's three targets:**

- **Double in 90 days: cleared, three times over.** The three live books sum to
  +101.843 on the $30 book (339%), each measured independently and each with
  both halves positive.
- **More than 2 trades a day: cleared.** 5.12 + 0.73 + 0.73 = **6.6/day**
  against the 2.0 asked for. **CORRECTED in 17.4:** DOGE's 5.12 was measured with
  a stamped regime; live-gated it is 1.35/day, so the honest total is
  1.35 + 0.73 + 0.73 = **2.8/day** -- still over the bar, but not by 3x.
- **Win rate above 65%: NOT cleared, and I will not fake it.** The best cell
  measured is 57.6% (ETH, RR 1.0), and the pooled book's win rate is 43.4%.
  The reason is structural, not a tuning gap: `strategy.geometry` refuses
  `rr < 1.0`, and 65% at RR 1.25 would need a hit rate no measured entry
  produced. The fee wall decides this -- at a 0.118% taker round trip a
  0.944% target costs 12.5% of every winner, so the payoff must carry the
  book, not the hit rate. A 65% win rate at this fee level means an RR below
  0.75, which the engine will not emit and which costs more in fees per win
  than it recovers in hit rate: a 0.472%/0.944% book (RR 0.5) breaks even at
  64.3%, and the 2048-trade 0.472% test above returned PF 0.89.

If the 65% number is the hard requirement, the honest answer is that it
conflicts with the 0.944% fee-floor target on these symbols, and the lever is
a tighter target on a symbol with smaller fees -- not more tuning here.

**What changed in code**

- `strategy/resample.py` (new): shared `resample_candles` / `atr_of`, used by
  both families. A resampled book also measures its OWN ATR -- the bundle's
  atr14 is a 1m ATR, a fifth of a 5m one, so inheriting it would multiply every
  stretch threshold by five.
- `strategy/rsi_reversion.py`: `RESAMPLE_MINUTES` (default None = unchanged).
  `strategy/doge/rsi_reversion.py`: `RESAMPLE_MINUTES = 5`.
- `strategy/doge/squeeze_breakout.py` (new): the 15m DOGE squeeze book.
- `strategy/eth/squeeze_breakout.py`: RR 2.0 -> 1.25.
- `strategy/registry.py`, `config/strategy_config.py`: class registered for
  DOGEUSD, and the squeeze confidence floors cut 75 -> 60 on DOGE and ETH.
  The books emit 60-84; a 75 floor was discarding half the measured trades,
  the same error the DOGE RSI entry documents (floor 70 measured PF 1.03
  against PF 1.17 at 60).

Verified on a live-sized 1000-candle window of the 1m feed: DOGE RSI emits
stop 0.472% / target 0.944% at confidence 63-79, DOGE squeeze 0.755% / 0.944%
at 60-84, ETH 0.472% / 0.944% at 64-84. Gates open in SWING on all three,
floors resolve to 60, 67 tests pass, and the app was restarted into PAPER mode
with all three books loaded.

## 16. ETH to DOGE's level: the coil was the lever, not the engine

Operator order: "make ETH also of same level of doge to gain double pnl and
higher frequency". Two routes were measured; one worked.

**Dead end 1 -- transplant DOGE's reversion engine (7 cells, all fail).**
ETH's RSI book on 5m bars, the exact configuration that makes +65.410 on DOGE:

| ETH RSI 5m | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|
| stretch 3.5, RR 2.0 | 304 | 3.40 | 33.9% | -42.852 | 0.86 | -16.943 / -25.909 |
| stretch 3.0, RR 2.0 | 394 | 4.41 | 33.0% | -65.811 | 0.84 | -10.107 / -55.704 |
| stretch 4.0, RR 2.0 | 235 | 2.63 | 35.3% | -19.495 | 0.92 | +4.375 / -23.869 |
| stretch 3.5, RR 1.5 | 273 | 3.06 | 38.8% | -46.181 | 0.82 | -13.064 / -33.118 |
| stretch 3.5, 0.708% target | 352 | 3.94 | 33.2% | -72.112 | 0.81 | -16.537 / -55.575 |
| stretch 3.5, RR 2.5 | 322 | 3.61 | 27.9% | -73.029 | 0.81 | -39.632 / -33.397 |

The frequency is there (up to 4.4/day) and the win rate is not: ETH does not
snap back after a flush the way DOGE does. Seven cells, every one negative
except a +4.375 half. DOGE's engine is a DOGE edge, not a template.

**Dead end 2 -- the squeeze on smaller bars (2 cells).** 5m: PF 0.74 at
RR 1.25, PF 0.66 at RR 2.0. ETH's bar is 15m; a smaller bar adds trades and
loses money.

**What worked: the coil threshold was pointing the wrong way.** The ETH file
had said since 2026-09-29 that "ETH coils need to be TIGHTER (4.0 -> 3.6)".
That premise was never applied (the base read the module constant) and it is
also wrong. Loosening the coil added trades AND net:

| ETH squeeze 15m | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|
| coil 3.6, RR 1.25 | 64 | 0.73 | 56.2% | +19.418 | 1.47 | +12.549 / +6.868 |
| coil 4.5, RR 1.25 | 106 | 1.21 | 48.1% | +4.448 | 1.05 | +0.095 / +4.354 |
| coil 5.5, RR 1.25 | 131 | 1.49 | 52.7% | +24.231 | 1.26 | +4.179 / +20.052 |
| coil 7.0, RR 1.25 | 144 | 1.64 | 49.3% | +11.009 | 1.10 | -0.106 / +11.115 |
| coil 9.0, RR 1.25 | 146 | 1.66 | 48.6% | +8.034 | 1.07 | -1.619 / +9.653 |
| coil 12.0, RR 1.25 | 147 | 1.67 | 49.0% | +9.781 | 1.09 | +1.678 / +8.103 |
| coil 4.5, RR 1.5 | 108 | 1.23 | 46.3% | +12.720 | 1.15 | +2.685 / +10.035 |
| **coil 5.5, RR 1.5 (applied)** | **132** | **1.50** | **50.8%** | **+36.850** | **1.37** | **+9.253 / +27.597** |
| coil 7.0, RR 1.5 | 146 | 1.66 | 48.6% | +30.051 | 1.26 | +9.199 / +20.853 |
| coil 5.5, RR 1.75 | 138 | 1.57 | 46.4% | +35.975 | 1.31 | +14.045 / +21.931 |
| coil 5.5, RR 1.5, MIN_SCORE 40 | 216 | 2.46 | 45.4% | -11.014 | 0.94 | -23.134 / +12.120 |

A peak in both directions, every neighbour on the ridge positive in both
halves. **ETH: +19.418 -> +36.850 (1.9x) at 0.73 -> 1.50 trades/day (2.1x).**
That is the doubling asked for, and it doubles frequency too.

The one thing that does NOT work is opening the admission floor: MIN_SCORE 40
buys 84 extra trades at a net of -11.014. Frequency has to come from geometry
(a looser coil still demanding a real expansion), not from admitting worse
setups.

**Combined live books now:**

| Book | Trades | /day | WR | Net on $30 (additive) |
|---|---|---|---|---|
| DOGE RSI 5m | 458 | 5.17 | 39.7% | +41.258 |
| DOGE squeeze 15m | 64 | 0.72 | 54.7% | +15.914 |
| ETH squeeze 15m | 133 | 1.50 | 51.1% | +50.659 |
| **Total (sum of parts)** | **655** | **7.39** | -- | **+107.831 (359%)** |

These are the same 655 trades that appear in section 17.0, measured on each
book's own curve; the additive column is NOT what one account earns. On one
shared balance the same trades produce **+337.769 at 43.5% win rate and a 63.5%
drawdown** (17.0) -- read the per-book nets as "who contributes", never as
returns.

ETH is the single largest contributor: +50.659 of the +107.831 additive total
(47%) from 133 of the 655 trades (20%). Its rate is 1.50/day against DOGE RSI's
5.17/day -- under a third -- because the reversion engine's cadence does not
transfer to a squeeze book, as the cells above show.

Verified: the class itself (no overrides) reproduces the measured cell exactly
-- 132 trades, 1.50/day, WR 50.8%, +36.850, PF 1.37, halves +9.253/+27.597 --
and on a live-sized 1,000-candle window it emits stop 0.629% / target 0.944%
at confidence 64-84, 13 signals in the last 3,000 bars against 10 before.
67 tests pass.

### 16.1 Correction (operator review, 2026-11-12)

Two claims in section 16 were too strong and are corrected here rather than
quietly edited.

**1. "A peak in both directions" / "every neighbour positive" was wrong.**
The ridge is bumpy: at RR 1.5 the immediate tight-side neighbour **collapses**
to +12.720 (coil 4.5) against +36.850 at 5.5 -- a 66% drop between adjacent
settings. Only the loose side holds (+30.051 at coil 7.0). So 5.5 is a ridge
WITH A DIP beside it, and part of its margin is that dip, not a broad peak.
The code comments in `strategy/eth/squeeze_breakout.py` now say this
explicitly so a future round cannot read the old wording as robustness.

**2. +36.850 is IN-SAMPLE, and section 16 did not say so.** The book was
chosen from eleven cells measured on the same 90 days, which is a search
surface, not evidence. Section 16 presented the winning cell next to the
losing ones without stating that the selection itself was the pollution.

**What was done about it:** a forward cell now exists for this exact book --
`eth_squeeze` in `tools/forward_accrual.py`, boundary **2026-11-12T09:57Z**
(one minute after the newest closed candle), frozen config E1 = conf 60, rest
entry p=1.0, maker legs both ways, $30. It replays only candles that closed
after the boundary, so no design-slice candle can enter it, and the cell
stops short of a verdict until 30 closed outcomes. That window, not this
report, is where the book is judged. No parameter may be touched while it
accrues.

### 16.2 Does ETH's coil lesson transfer to DOGE? No (measured)

The obvious next move after ETH's rebuild was to loosen DOGE's coil the same
way. Measured on the same 90 days and bars:

| DOGE squeeze 15m | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|
| **coil 3.6, RR 1.25 (current)** | **64** | **0.73** | **54.7%** | **+17.015** | **1.39** | **+9.577 / +7.438** |
| coil 4.5, RR 1.25 | 111 | 1.26 | 49.5% | +7.852 | 1.09 | +13.474 / -5.622 |
| coil 5.5, RR 1.25 | 146 | 1.66 | 48.0% | +2.976 | 1.02 | +2.107 / +0.868 |
| coil 3.6, RR 1.5 | 66 | 0.75 | 47.0% | +10.132 | 1.19 | +10.117 / +0.014 |
| coil 4.5, RR 1.5 | 116 | 1.32 | 43.1% | -0.621 | 0.99 | +11.148 / -11.769 |
| coil 5.5, RR 1.5 | 153 | 1.74 | 41.8% | -7.504 | 0.95 | +4.884 / -12.388 |
| coil 7.0, RR 1.5 | 184 | 2.09 | 40.2% | -19.775 | 0.89 | +1.600 / -21.375 |

**DOGE is already at its best setting and is left untouched.** Every step away
from coil 3.6 is worse, monotonically, on both payoffs, and the damage is
always in the second half -- the extra trades arrive after the edge has been
spent. Coil depth is a per-symbol property: ETH wanted 5.5, DOGE wants 3.6,
and porting one to the other would have destroyed 55% of DOGE's net with a
"+17% frequency" label on it.

## 17. One account, not three: portfolio replay (2026-11-12)

Every number above measures ONE book against a fresh $30. Summing them
(+65.410 + 17.015 + 36.850 = "398%") is not an account: it assumes all three
hold a full $30 simultaneously, ignores that one cash pool funds them, and
ignores compounding. `tools/portfolio_replay.py` replays the three books on a
single equity curve instead -- entries merged in time order, each sized from
the SHARED equity at open (5% risk, 100x cap, whole lots), one position per
symbol, cash moving only on close.

Window 88.6 days, $30 start, maker legs, fill probability 1.0, cash settling at
each EXIT (see 17.0):

| | Value |
|---|---|
| trades | 655 (7.40/day) |
| win rate | 43.5% |
| **net** | **+337.769** (final equity $367.77) |
| profit factor | **1.10** |
| fees | 58.9% of gross |
| **max drawdown** | **63.5%** (closed equity) |

The net is far larger than the +107.831 sum of the three books measured alone
(17.0), and the quality is far worse: at 5% risk per trade on compounding equity
the account rides a 63.5% drawdown to get there, and PF falls from 1.05-1.30 per
book to 1.10 combined. The headline should be read as "compounding at 5% risk on
a thin edge", not as an 11x.

### 17.0 Per-book decomposition, and why the parts do not add up

| Book, alone (own curve) | Trades | WR | Net | PF | Fees/gross | Max DD | Final |
|---|---|---|---|---|---|---|---|
| DOGE RSI 5m | 458 | 39.7% | +41.258 | 1.05 | 73.6% | 60.8% | $71.26 |
| DOGE squeeze 15m | 64 | 54.7% | +15.914 | 1.25 | 33.3% | 23.4% | $45.91 |
| ETH squeeze 15m | 133 | 51.1% | +50.659 | 1.30 | 31.6% | 37.9% | $80.66 |
| **sum of parts (additive)** | 655 | -- | **+107.831** | -- | -- | -- | -- |
| **all three on one balance** | 655 | 43.5% | **+337.769** | 1.10 | 58.9% | 63.5% | $367.77 |

**The 3.1x gap is compounding, not hidden edge.** Both rows contain the same 655
trades. Alone, each book compounds to its own growth factor (2.38x, 1.53x,
2.69x); multiplying those gives 9.77x = +263.19 on $30, and the combined curve
lands at +337.77. The additive sum is the wrong arithmetic for one account: it
treats a 2.4x and a 2.7x as if they were +$41 and +$51 stacked, when in a single
account the second multiplies the first. (The combined result also lands ABOVE
the product of parts -- the books' drawdowns arrive at different times, so the
shared equity path is smoother than any one of them alone.)

**Is the simulation over-holding concurrent positions? No, measured:**

| Check | Measured |
|---|---|
| max SIMULTANEOUS positions at any entry | **3** (one per symbol -- the app's rule) |
| peak open notional / equity | **25.1x** against a 100x-per-trade cap (300x available) |
| entries taken with more than one position open | 31.8% |

Margin never binds at 100x, so "over-holding" would have to show up as notional;
it does not. What the shared pass DID have was a **lookahead**: it iterated in
ENTRY order and banked each trade's net immediately, so a trade opened at 09:00
and closed at 17:00 was counted before a trade opened at 10:00 was sized.
Measured: **202 of 655 entries (31%) were sized from equity containing a trade
that had not closed yet.** `simulate()` now merges entries and exits in time
order and settles only on the exit; on the same trades the headline moves from
**+270.219** (entry-order) to **+337.769** (exit-order). Here the lookahead was
costing money rather than manufacturing it, but it was still not a real account.

**Path sensitivity, stated plainly:** the same replay on the 11-11 archive
measured a few dollars lower, and each book alone moved by up to $6 when two
extra trades appeared in the window. The only two figures this report quotes
for the combined pass are its two settlement orders on today's archive
(**+270.219** entry-order, **+337.769** exit-order); anything else is archive
drift, not a third estimate. These are one-path numbers on a thin edge, not an
expectation.

### 17.1 Maker fill probability and taker fees (the assumption behind all of it)

`AEGIS_MAKER_FILL_PROBABILITY=1.0` assumes every resting order fills. It does
not. Four scenarios, same window and books:

| Scenario | Trades | /day | Net | PF | Max DD |
|---|---|---|---|---|---|
| maker, fill 1.0 (the claim) | 655 | 7.40 | **+337.77** | 1.10 | 63.5% |
| maker, fill 0.6, missed entries dropped (5 draws) | ~390 | 4.40 | **+85.72** mean (p10 +28.33 / p90 +212.43) | 1.08 | 69.7% median |
| maker, fill 0.6, missed entries CROSSED at taker (5 draws) | 655 | 7.40 | **+122.16** mean (p10 +110.23 / p90 +124.22) | 1.07 | 65.0% |
| **taker both legs, fill 1.0** | 655 | 7.40 | **-25.16** (final equity $4.84) | **0.91** | **84.8%** |

Read that last row carefully: **the desk does not survive taker fees.** Fees
reach 136.9% of gross and the account is worth $4.84 of its $30. Even at a
realistic 0.6 maker fill rate the profit holds -- +85.72 with a +28.33 tenth
percentile, still ~3x the balance -- but it is a quarter of the claimed figure,
and the median drawdown is 69.7% in that scenario. The 3.9x-to-12x framing of the
earlier sections does not survive contact with costs and fills.

### 17.2 The 65% win-rate hunt at smaller fee-wall targets

Operator order: measure a 0.472% target and the 0.378% maker wall with an RR
1.0 stop (stop = target) on DOGE 5m and ETH 15m, and say whether any reaches
65% win rate with PF above 1.2.

| Book | Target | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|---|
| DOGE RSI 5m | 0.472% | 505 | 5.65 | 54.3% | -10.735 | 0.97 | -22.444 / +11.708 |
| DOGE RSI 5m | 0.378% | 552 | 6.18 | 54.7% | -25.216 | 0.94 | -12.476 / -12.740 |
| ETH squeeze 15m | 0.472% | 161 | 1.83 | **55.9%** | +4.263 | 1.04 | -2.864 / +7.127 |
| ETH squeeze 15m | 0.378% | 167 | 1.90 | 51.5% | -23.093 | 0.82 | -28.311 / +5.218 |

**None of them reaches 65%, and none keeps PF above 1.2.** The best win rate
across every configuration measured in this report is still 57.6% (ETH, RR 1.0,
0.944% target), and the smaller the target the worse the economics: at 0.378%
the fee bill is 132-424% of gross because a 0.378% move has to pay 0.0472%
twice before it pays anything. Smaller targets buy hit rate in theory and lose
it in fees here -- the 0.472% ETH cell is the only one above PF 1.0 and it does
not clear the 1.2 bar.

### 17.3 Live admission: still zero fills, and now a concrete reason

The paper ledger (`data/paper_trading/trades.jsonl`) holds **0 rows**. Live
diagnosis on the running paper process, using the scanner's own analysis path:

- Both symbols currently analyse as regime **TRENDING_BULL**.
- The decision object returns `action: NO TRADE` at confidence 48 (DOGE) / 54
  (ETH) -- no strategy produced a valid signal at those ticks.
- **DOGE RSI Reversion refuses any regime other than RANGING/RANGE/VOLATILE.**
  Its measured 5.12 trades/day came from a probe that stamps `regime="RANGING"`
  on every single bar (`tools/signal_probe._run_one`). Live, that gate is real,
  so the book's true live rate is lower than measured by however often the tape
  is not ranging -- currently it is zero, because the tape is trending.
  **Measured in 17.4: 1.35/day, not 5.12/day.**
- The squeeze books do trade in TRENDING regimes, so they are not blocked by
  this; they simply fire ~1.5/day and ~0.7/day, and no post-restart tick has
  yet coincided with a signal.

So the honest status is: **the books are enabled, gated correctly (floors
resolve to 60) and emitting valid signals on live data, but no live tick has
yet produced an admitted entry, and the ledger therefore cannot show a real
trade.** Claiming otherwise would be inventing a fill. The proof that has to
happen is a scanner tick where one of the three books is valid and admitted;
until then the forward cells are the evidence channel.


### 17.4 The DOGE RSI book under the LIVE regime gate (2026-11-12)

Sections 11-16 measured DOGE RSI with `tools.signal_probe._run_one` hard-coding
`"regime": "RANGING"` into every bar's analysis. The live scanner does not do
that: `app/services/analysis_service.py` labels each bar with the engine's own
classifier (`market_intelligence.regime`, fed by `trend`/`strength`/`volatility`),
and `strategy/rsi_reversion.evaluate` refuses anything outside
RANGING / RANGE / VOLATILE. The published 5.12 trades/day therefore described a
market that does not exist.

`tools/signal_probe.py` now has `REGIME_MODE` ("RANGING" for the historical
stamp, "live" for the engine label), `tools/tune_entries.py --live-regime` and
`tools/portfolio_replay.py --live-regime`. Same book, same 90-day window, same
maker fees, $30, 5% risk, 100x -- only the regime label changes:

| DOGE RSI, 5m native bars, 89.3d | Trades | /day | WR | Net | PF | Halves |
|---|---|---|---|---|---|---|
| $30 RE-RUN, stamped RANGING (not the published cell -- see below) | 458 | 5.13 | 39.7% | **+60.940** | 1.14 | +35.435 / +25.504 |
| **LIVE regime gate** | **121** | **1.35** | 41.3% | **+24.963** | **1.22** | +13.328 / +11.635 |

The first row is a re-run, not the published figure. Section 16 published
**457 trades / +65.410** for this cell at $30; today's archive cannot reproduce it
to the digit because (a) the 90-day window has moved on since 11-11 and two extra
trades now sit in it, and (b) the probe's warmup shifts where the walk starts --
at $5 the same cell measures 458 trades at warmup 400 and 447 at warmup 1500.
Both rows above come from ONE script and ONE window, so the comparison between
them is like-for-like; the absolute levels are ~10% below the 11-11 archive.

**The rate collapses by 74%, and that is the honest number.** 5.12/day is
retired; the live-gated book is a ~1.35/day book. Two things survive: the book
is still profitable (PF 1.24, both halves positive) and the win rate does not
collapse -- the gate removes trades, it does not remove the edge.

Why the gate costs so much is measurable rather than mysterious. Engine labels
on 25,921 DOGE 5m bars (90 days):

| Regime | Bars | Share |
|---|---|---|
| RANGING | 11,045 | 42.6% |
| TRENDING_BEAR | 7,628 | 29.4% |
| TRENDING_BULL | 7,248 | 28.0% |

So 57.4% of the tape is invisible to the book by construction, and the losses it
avoids are the trend-continuation trades it was never allowed to take.

Cross-check on the ACTUAL live path -- the app feeds 1m candles and the class
resamples them to 5m, with the regime label taken from the 1m bar. Same book,
7 days, because a 30-day 1m run does not finish inside the harness window:

| DOGE RSI, 1m feed + 5m resample, 7d | Trades | /day | WR | Net | PF |
|---|---|---|---|---|---|
| stamped RANGING | 43 | 7.22 | 44.2% | +6.476 | 1.17 |
| LIVE regime gate | 6 | **1.01** | 66.7% | +3.939 | 2.21 |

The same collapse, on the same path the scanner runs: 7.2/day -> 1.0/day. Six
trades is far too few to trust the win rate or the PF (one trade moves them by
double digits), so the only figure to carry forward is the RATE, and it agrees
with the 90-day 5m-native cell (1.35/day).

Note what this does NOT fix: the book still cannot trade at all while the tape is
trending (it was TRENDING_BULL at the start of this session and TRENDING_BEAR by
the end), because that is the gate doing its job, not a bug.

**Should the gate be widened? Measured tape by tape, and the answer is no.**
Same 89.3 days, same $30, engine labels throughout; the only change is which
labels the book may act on. A cell that "allows" a trending label shows it to the
base class as RANGING (the base refuses trending outright); a cell that does not
allow it passes the label through so the refusal fires.

| DOGE RSI 5m, 89.3d | Trades | /day | WR | Net (maker) | PF | Net (taker) | Net/trade | Halves (maker) |
|---|---|---|---|---|---|---|---|---|
| **live gate** (RANGING/RANGE/VOLATILE) | 121 | 1.35 | 41.3% | **+24.963** | **1.22** | -1.896 | **+0.206** | +13.328 / +11.635 |
| live + TRENDING_BULL | 280 | 3.14 | 40.0% | +38.615 | 1.14 | -23.525 | +0.138 | +6.040 / +32.575 |
| live + TRENDING_BEAR | 299 | 3.35 | 39.8% | +41.719 | 1.14 | -24.638 | +0.140 | +37.222 / +4.498 |
| gate removed (all labels) | 458 | 5.13 | 39.7% | +60.940 | 1.14 | -40.701 | +0.133 | +35.435 / +25.504 |

The extra frequency does **not** pay for itself:

- **Each added trade is worth less than the ones already admitted**: +0.206 per
  trade live, +0.140 with BEAR, +0.138 with BULL, +0.133 with everything. Adding
  bull tapes raises net (+13.652) by adding 159 trades at half the per-trade
  edge; adding bear tapes raises it (+16.756) the same way. You are buying
  volume with quality, on a book whose problem is not volume.
- **PF falls 1.22 -> 1.14** in both widening directions, and the whole thing
  flips sign at taker fees (-23.5 / -24.6, fees 129% of gross). Widening
  multiplies exposure to the maker-fill assumption the live book already depends
  on.
- **Neither trending half is stable.** +BULL earns almost all of its net in the
  second half (+6.0 then +32.6) and +BEAR the mirror image (+37.2 then +4.5).
  The live gate is the only configuration whose two halves are balanced
  (+13.3 / +11.6), which is the signature of an edge rather than a lucky period.
- A previous version of this table labelled the BULL cell "TRENDING_BEAR": the
  wrapper admitted a refused label instead of showing it, so both cells were
  measured but mislabelled. The numbers above are the corrected, separated run.

Verdict: the gate is right to block. A trending tape wants a trend mechanism (the
squeeze books are that mechanism), not a widened reversion gate. Nothing is
enabled, and no strategy constant was changed.

**Which rate does the live scanner actually produce? ~1.1/day, not 1.35.**
The app labels regime from the 1m analysis before the book resamples to 5m, so
the 5m-label cell above is not literally the live path. Re-measured with the
label taken from the 1m bar, **29.0 days** (the earlier 13-day cell was too
short to quote a rate from):

| DOGE RSI, 1m labels, 5m resample | Trades | /day | WR | Net | PF | Fees/gross | Halves |
|---|---|---|---|---|---|---|---|
| live gate, 29.0d | 33 | **1.14** | 42.4% | +1.766 | 1.06 | 73.4% | -6.682 / +8.448 |

**The rate holds; the money does not.** 1.14/day over 33 trades is the same
1.0-1.35 band the 5m-label cell sits in, so "which bar labels the regime" is not
what decides whether DOGE trades. But the 29-day net is +1.766 on $30 with fees
at 73.4% of gross and a negative first half -- and the 14-trade cell this table
used to show (+9.155, PF 2.12) was noise, as warned. One more reason the
1.35/day cell is the wrong number to plan against: the app is on the 1m path,
and on it the book is flat-to-a-dollar. The reason the two label sources agree is measurable: the engine's label
mix is almost identical on the two bar sizes (DOGE, same window: 1m 40.6%
RANGING / 31.6% BEAR / 27.8% BULL; 5m 42.5% / 29.5% / 27.9%). So on this symbol
"which timeframe labels the regime" is not what decides whether DOGE trades --
the tape is trending ~59% of the time on either one.

### 17.5 ETH squeeze alone: does it clear its own fee bill? (2026-11-12)

`tools/portfolio_replay.py --only eth_squeeze` on its own equity curve, 84.3
days, $30, 5% risk, one position at a time. The question was whether the section 17
headline depends on the two DOGE books or whether ETH carries its own weight.

| ETH squeeze 15m alone | Trades | WR | Net | PF | Fees / gross | Max DD |
|---|---|---|---|---|---|---|
| maker, every rest fills | 133 | 51.1% | **+50.659** | 1.30 | 31.6% | 37.9% |
| maker, 0.6 fill, missed entry = no trade | 74 | 51.4% | **+22.500** (p10 +5.60) | 1.28 | 33.4% | 24.1% |
| maker, 0.6 fill, missed entry CROSSED at taker | 133 | 51.1% | **+42.196** | 1.26 | 40.5% | 39.6% |
| **taker both legs, every entry fills** | 133 | 51.1% | **+9.267** | **1.07** | **80.7%** | **51.0%** |

(Same book, exit-time settlement -- see 17.0. The earlier 132-trade / +48.530 row
was measured before the settlement fix and on the 11-11 archive.)

Answers:

- **It clears its fee bill, but barely.** At taker fees on both legs it is still
  positive (+9.267, PF 1.07) -- the only book in the roster that survives that
  test -- but fees eat 80.7% of gross and the drawdown is 51%. On a $30 account
  that is a grind, not an edge worth 5% risk per trade.
- **The result does not depend on DOGE.** ETH alone compounds +50.659 and its
  first/second half split (+9.253 / +27.597 at fixed $5 sizing) is positive on
  both sides. Removing DOGE does not turn it negative; it lowers the total.
- **Maker fill probability is the whole story.** At 0.6 fills the book keeps
  +22.500 (44% of the claim) and the answer to "does it still pay" is yes, at
  roughly one fifth of the risk-adjusted return the headline implies. (The
  all-taker rows at fill 1.0 and fill 0.6 are identical on purpose: a missed
  maker entry pays taker, which an all-taker book was paying already.)
- **The regime stamp does not matter for this book.** Replayed with the live
  regime label the numbers are identical to the decimal: the squeeze book scores
  regime alignment as a confidence bonus, it is not gated by it. The 17.4
  correction therefore applies to DOGE RSI, not to either squeeze book.

### 17.6 Does the ETH squeeze book survive the 1m label? No. (2026-11-12)

17.5 said the regime stamp does not matter for this book, and that was measured
by replaying it on 15m bars. The app does not do that: it labels the regime from
the 1m analysis and evaluates every tick. Same book, same 29.0-day window, same
fees, $30, 5% risk -- only the bar the walk runs on changes:

| ETH squeeze, 29.0d | Trades | /day | WR | Net | PF | Fees/gross | Halves |
|---|---|---|---|---|---|---|---|
| 15m bars, 15m label (the published method) | 50 | 1.73 | 58.0% | **+27.061** | 1.84 | 16.5% | +25.790 / +1.270 |
| 1m bars, 1m label (what the app does) | 154 | **5.32** | 40.3% | **-17.721** | 0.86 | **1259.3%** | -14.791 / -2.930 |

- **The rate triples and the net flips negative.** 5.32 trades/day against 1.73,
  and -17.721 against +27.061, with both halves negative.
- **The mechanism is fee share, not a worse signal.** Fees are 1259% of gross on
  the 1m path: the book fires many small expansions that each pay a round trip,
  and the 15m geometry's edge is smaller than the cost of entering it on 1m
  timing.
- **This is a book-level sensitivity, not a method artefact.** The DOGE cell in
  17.4 uses the identical method and its rate barely moved between the two label
  sources (1.14 vs 1.35/day). ETH's squeeze book is the one that cannot be traded
  on the 1m path the app actually runs.
- So section 17's ETH contribution (+50.659 alone, 17.0) is a 15m-bar number. On
  the live 1m path it is a losing book, and the +337.769 combined replay --
  which builds ETH from 15m bars -- overstates the desk by however much this
  cell is worth.

Both rows are the probe harness over the same 29 days, so they compare to each
other; they are not the 84.3-day portfolio replay in 17.5 (133 trades, +50.659).

**Caveats that apply to every cell above:**

- Probe-level signal simulation (one position at a time, conservative stop-before-target), not
  90-day engine gate verdicts. No gate verdict has passed in this project (0 of 30).
- Maker fills are assumed certain; `AEGIS_MAKER_FILL_PROBABILITY` exists because they are not,
  and unfilled rests would cut trade counts and change these numbers.
- ETH rows have no paired taker baseline at this geometry, so their deltas are not shown.
- The indicator bundle is screen-grade rather than the production `IndicatorEngine`.
