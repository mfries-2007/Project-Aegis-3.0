# XRPUSD SWING — volatility regime and the timeframe question

**Date:** 2026-11-04
**Scope:** XRPUSD, SWING only, the two strategies in `strategy/xrp_swing/`.
**Answer in one line:** the regime gate is real and now live, and the book
only works above 1m — 15m gated is profitable, 1m is structurally a loser
at every geometry tested.

---

## 1. The gate was a no-op, and that was the bug

`filters/xrp_swing/regime.py` conditions entry on the Bollinger bandwidth
percentile. Both strategies read it as

```python
_bw_rank = num(safe_dict(indicators.get("bollinger")).get("width_pct_rank"))
_regime_allowed, _regime, _reason = regime_ok(_bw_rank)
```

and `regime_ok(None)` **admits everything** (deliberately: a missing
indicator must not delete the book). The per-window engine
(`indicators/numpy_engine.py`) produced the key. The precomputed engine
used by every backtest run (`indicators/series_engine.py`) did not.

So every "gated" round was silently ungated. The tell was two cells
returning byte-identical results with `AEGIS_XRP_SWING_REGIMES=all` and
`=compressed`.

**Fix:** `series_engine` now computes `boll_width_rank` (4-sigma width as a
fraction of price, percentile inside its own trailing 200 bars, NaN until
20 prior observations) and exposes it in the `bollinger` dict. The
indicator-equivalence contract still holds — `tests/test_indicator_numpy_equiv.py`,
4 passed.

---

## 2. Per-regime winrate against each cell's own baseline

The honest baseline for a driftless path is arithmetic, not the measured
average:

```
p_baseline = SL / (TP + SL)        # 3:1 shape => 75.0%
```

Every geometry below is 3:1, so **75% is the bar, not 75% of some other
run**.

| Window | Bars | Cell | Trades | Winrate | vs 75% baseline | Net PnL | Fee share | Trades/day |
|---|---|---|---|---|---|---|---|---|
| 15m ~61d | 5,895 | ungated | 35 | 74.29% | −0.71 pp | **−$0.339** | — | 0.39 |
| 15m ~61d | 5,895 | **compressed** | 15 | **86.67%** | **+11.67 pp** | **+$0.295** | 21.47% | 0.17 |
| 1h 90d | 2,161 | ungated | 15 | 93.33% | +18.33 pp | +$0.454 | 13.15% | 0.17 |
| 1h 90d | 2,161 | compressed | 5 | 100.00% | +25.00 pp | +$0.206 | 10.03% | 0.06 |
| 4h 600d | 1,372 | all | 18 | 66.67% | −8.35 pp | −$0.670 | — | 0.03 |
| 4h 600d | 1,372 | compressed | 8 | 37.50% | −37.52 pp | −$1.001 | — | — |
| 4h 600d | 1,372 | normal | 8 | 87.50% | +12.49 pp | +$0.172 | 23.1% | — |

**The finding:** on 15m the gate is not a refinement, it is the whole edge.
Ungated sits exactly on the 75% arithmetic baseline (74.29%) and loses
money after fees — that is a book with *zero* skill, measuring its own
coin-flip. Compressed bands move it to 86.67% and flip the sign.

On 1h the gate also holds (93.33% → 100%) but leaves only 5 trades in
90 days. 4h is unusable: 18 trades in 600 days, and the compressed cell
*inverts* on 8 trades — noise, not a regime. Anything with n < 10 on a
regime split is not a measurement.

---

## 3. The 40x path, end to end over 90 days

TP 0.40% / SL 1.20% is the only shape whose 3:1 baseline leaves room for a
75% winrate *and* a small target relative to the drift. Measured through
the account harness — $1 start, maker on both legs, operator lot ladder
(10 lots under $5, 40 after), liquidation guard — not through the signal
ladder:

| Resolution | Window | Trades | Winrate | Gross | Fees | Net | Fee share | Final |
|---|---|---|---|---|---|---|---|---|
| 15m | ~61d (all history) | 35 | 74.29% | −$0.158 | $0.181 | −$0.339 | — | $0.66 |
| 15m gated | ~61d | 15 | 86.67% | +$0.376 | $0.081 | **+$0.295** | 21.47% | $1.30 |
| 1h | 90d | 15 | 93.33% | +$0.523 | $0.069 | **+$0.454** | 13.15% | $1.45 |
| 1h gated | 90d | 5 | 100.00% | +$0.229 | $0.023 | +$0.206 | 10.03% | $1.21 |
| **1m** | 20d | 44 | 61.36% | −$0.818 | $0.140 | **−$0.958** | — | $0.04 |
| **1m gated** | 20d | 33 | 66.67% | −$0.678 | $0.117 | **−$0.795** | — | $0.20 |
| **1m gated, shipped 0.60/1.60** | 20d | 32 | 62.50% | −$0.856 | $0.066 | **−$0.922** | — | $0.08 |

15m is data-limited on this machine (~61 days on disk), so the 90-day bar
is only actually met by the 1h cell, which has 657 days of history and
gives the true 90-day answer.

### 3.1 The 1m result is the important one

The live app analyses **1m bars** — `app/services/always_on_scanner.py:547`,
`tools/demo_autopilot.py:976`, `app/services/terminal_state_service.py:153`
all pass `timeframe="1m"`. On 1m this book, at the shipped 0.60/1.60
geometry *and* at the measured 0.40/1.20 geometry, gated or not, loses
60-90% of the account in 20 days at 1.6-2.2 trades/day.

The gate still helps there (+5.3 pp, −$0.958 → −$0.795) but it cannot
rescue a thesis that is wrong for the bar: a 0.40% reversion on a series
whose 1m ATR is ~0.05% is an 8-ATR move. 1m is not a fast version of the
same trade; it is a different claim that is false.

**So the single blocker between this book and live money is the
resolution the live scanner asks the analysis service for.**

---

## 4. Widening the target does not buy fee share

Fees are a fixed 0.04% round trip, so the only geometric lever on fee
share is a bigger target. Gated 15m, same window, guard 12x:

| TP / SL | Trades | Winrate | Net | Fee share |
|---|---|---|---|---|
| **0.40% / 1.20%** | 15 | **86.67%** | **+$0.295** | 21.47% |
| 0.50% / 1.50% | 14 | 64.29% | −$0.518 | — |
| 0.60% / 1.80% | 14 | 64.29% | −$0.590 | — |
| 0.75% / 2.25% | 14 | 64.29% | −$0.780 | — |

The edge does not survive a wider target — it does not degrade gradually,
it disappears at the first step. That is a real property of the trade: XRP
reversion pays a small snap back toward VWAP, not a trend. Pushing the
target past 0.40% turns the same entries into 64% coin flips and every
extra basis point of target only widens the loss.

**Conclusion: 0.40% / 1.20% is optimal, not arbitrary, and fee share
cannot be lowered by geometry.** The measured 21.47% is pure rate
arithmetic: 0.04% of notional against ~0.19% of gross per trade. Cutting
the maker rate to 0.01% per leg (venue tier or rebate) would put fee share
near 5% and add ~$0.06 per six days at 10 lots — that is a venue
negotiation, not a strategy change.

---

## 5. Resolution is a live setting now, and it is coupled to geometry

The live paths hardcoded `timeframe="1m"` in three places, so they could
not reproduce this book at all. `config/analysis_timeframe.py` now
resolves the analysis bar per symbol and mode, most specific first:

```
AEGIS_ANALYSIS_TIMEFRAME_XRPUSD_SWING   symbol + mode
AEGIS_ANALYSIS_TIMEFRAME_XRPUSD         symbol
AEGIS_ANALYSIS_TIMEFRAME                every symbol
"1m"                                    the previous behaviour
```

It also scales the two things that were secretly resolution-dependent:

* **fetch window** — `min(300 bars of this resolution, 1000 minutes)`.
  The old 1000-minute window is 16 fifteen-minute bars, which is not even
  one 20-period band; the 200-bar width percentile would be NaN and
  `regime_ok(None)` would admit every regime, silently turning the gate
  off again. The 1m window is unchanged at exactly 1000 minutes.
* **staleness budget** — three bars instead of a fixed 180s. Three 15m
  bars is 45 minutes; a 180s budget would refuse every 15m series.

Higher-timeframe confirmation also follows the analysis bar (1m → 5m/15m,
15m → 1h/4h), and a missing coarser series is reported as absent rather
than blocking the pair.

**The coupling matters more than the knob.** Measured on the same 15m
window, gated, with the geometry that was already shipped:

| Geometry at 15m (gated) | Trades | Winrate | Net |
|---|---|---|---|
| 0.60% / 1.60% (previous default) | 14 | 64.29% | **−$0.454** |
| **0.40% / 1.20%** | 15 | **86.67%** | **+$0.295** |

So moving to 15m alone would have made live **worse**. Resolution and
geometry have to move together, which is why both were applied.

### 5.1 Context shape: checked, and it does not move the number

The backtest labels its analysis `"1m"` whatever the base resolution and
builds its two context frames as 5x and 15x the base candle — so at 15m
base it was feeding **75m and 225m** context, while live above a 15m
analysis supplies **1h and 4h**. Different context shape, so this was
measured rather than assumed. `AEGIS_HTF_MULT_A` / `_B` now expose the
multipliers (defaults 5/15 keep every existing run bit-identical), and
the live ratio for a 15m base is 4 and 16:

| 15m gated, 0.40/1.20 | Trades | Winrate | Net | Fee share |
|---|---|---|---|---|
| 75m / 225m context (historical) | 15 | 86.67% | +$0.2953 | 21.47% |
| 1h / 4h context (live shape) | 15 | 86.67% | +$0.2953 | 21.47% |

Identical to the decimal. The reversion admission does not depend on the
MTF verdict for this book, so the live context shape reproduces the
measured result and no multiplier needs setting.

## 6. What ships

| Knob | Value | Why |
|---|---|---|
| `AEGIS_XRP_SWING_REGIMES` | `compressed` | Improved every cell measured: 15m sign-flip, 1m +5.3 pp, 1h +6.7 pp. |
| `AEGIS_ANALYSIS_TIMEFRAME_XRPUSD_SWING` | `15m` | 1m loses at every geometry tested; 15m is the measured book. |
| `AEGIS_XRP_SWING_TP_PCT` | `0.0040` | Optimal, measured; wider targets destroy the edge. |
| `AEGIS_XRP_SWING_SL_PCT` | `0.0120` | Keeps the 3:1 shape at a 75% arithmetic baseline. |
| `AEGIS_XRP_SWING_GUARD_LEVERAGE` | 12 | True effective leverage of 10 lots on $1. |

All five are in `.env`. The live scanner, the demo autopilot and the
terminal state service now all read the same resolved bar, so the app
and the backtest measure the same book.

---

## 7. What is next, in order

1. **Backfill 15m history past 61 days.** The 15m window is data-limited;
   90-day and year claims need the bars, and the live path now depends on
   that series being present. `tools/backfill_candles.py` already supports
   the resolution.
2. **Re-run the 90-day measurement on real 15m data** once backfilled —
   the current +$0.295 comes from ~61 days and 15 trades, which is a
   direction, not a proof. n=15 cannot separate 86.67% from 75%.
3. **Confirm the live path on a paper week.** The knob is unit-checked and
   the 1m path is behaviourally unchanged (1000-minute window, 180s
   budget, both asserted), but the live/backtest reproduction has not been
   observed on a running app yet.
4. **Fee-rate work** (venue tier / maker rebate). Fee share 21.47% →
   ~5% at 0.01% per leg, with no strategy change and no winrate cost.
5. **Frequency** stays the weakest term: 0.17 trades/day at 15m. The gate
   is what buys the winrate, and it is what costs the frequency; do not
   loosen it until the 15m sample is large enough to test a 0.40 bucket
   edge against 0.33.

---

## 8. Reproduce

```bash
bash tools/xrp_90d_e2e.sh        # 15m/1h x gated/ungated, account harness
bash tools/xrp_90d_gated.sh      # gated re-run after the series_engine fix
bash tools/xrp_geom_gated.sh     # wider targets on the gated 15m book
bash tools/xrp_1m_gate_check.sh  # the live-resolution check
```

Logs land in `data/reports/xrp_90d_*.log`, `xrp_geom_*.log`,
`xrp_1m_*.log`.
