# XRPUSD SWING — 1h frequency campaign

**Date:** 2026-11-04
**Starting cell:** 1h, 90 days, TP 0.40% / SL 1.20%, 15 trades at **93.33%**
winrate, **+$0.4542**, fee share 13.15%.
**Goal:** more trades at the same winrate, keeping PnL positive and the fee
share under the 20% mark.

**Result:** 15 → **25 trades** (+67%), winrate **88.00%**, net
**+$0.5097** (higher than the starting cell), fee share 18.97%, and the
improvement holds on windows it was not chosen on — including one where
the starting config **loses money**.

---

## 1. The dials had to become knobs first

Only three admission rules were overridable (`TP_PCT`, `SL_PCT`,
`GUARD_LEVERAGE`) plus stretch/ADX on the VWAP strategy. The rest were
literals in the class body, so no round could measure what they cost.

`filters/xrp_swing/knobs.py` now exposes all of them, with the same two
rules as the geometry knobs: unset means the strategy constant, and an
unparseable value means the same (never 0 — a typo must not silently make
a filter infinitely strict and manufacture a "result" that is a parsing
bug).

| Knob | Meaning |
|---|---|
| `AEGIS_XRP_SWING_MAX_ADX` | tape ceiling — fade only a flat tape |
| `AEGIS_XRP_SWING_MIN_STRETCH` | VWAP distance, in ATR |
| `AEGIS_XRP_SWING_MIN_BREACH` | Bollinger breach, in ATR |
| `AEGIS_XRP_SWING_RSI_BUY` / `_SELL` | exhaustion thresholds |

The harness (`tools/xrp_swing_sixday.py`) now reads its own forced
variables with `setdefault`, so a round can vary `CONFIRM_BARS`, the
reversion score floor and the 60/70/85 verdict tiers without editing it.
Unset still gives the historical values.

---

## 2. Liveness proof before trusting any sweep

Four dials returned **byte-identical** results on the first pass (stretch
1.5, stretch 1.2, confirm 1, confidence 55). That is the same signature the
volatility gate showed last week when it turned out to be a silent no-op,
so each was driven to an extreme that must empty the book.

| Probe | Trades | Verdict |
|---|---|---|
| control | 15 | — |
| `MIN_STRETCH=10` | 7 | **wired** (not the binding gate between 1.2 and 2.0) |
| `RSI_BUY=1 / SELL=99` | 0 | **wired** |
| `MIN_ENTRY_CONFIDENCE=99` | 0 | **wired** |
| `CONFIRM_BARS=5` | 15 | **DEAD on this path** |
| `MIN_BREACH=5` | 15 | inconclusive — Range Fade never fires at 1h |

Two real findings came out of that, neither of which the sweep alone would
have revealed:

* **`AEGIS_REVERSION_CONFIRM_BARS` does not reach this decision path.**
  Five bars of required agreement changes nothing. This is a dead seam of
  the same class as the regime gate. It is not blocking frequency — the
  gate simply never applies — but it must not be counted as protection
  the book actually has.
* **Range Fade contributes zero trades at 1h.** All base trades are
  "Swing VWAP Reversion". The book is effectively ONE strategy on this
  timeframe, so `MIN_BREACH` is untestable here and the two-strategy
  premise does not hold at 1h.

---

## 3. Round 1 — one dial at a time (1h, 90d, all regimes)

| Variant | Trades | Winrate | Net | Fee share |
|---|---|---|---|---|
| base | 15 | 93.33% | +$0.4542 | 13.15% |
| ADX 28 | 19 | 89.47% | +$0.4505 | 16.26% |
| ADX 35 | 23 | 86.96% | +$0.4248 | 20.59% |
| stretch 1.5 / 1.2 | 15 | 93.33% | +$0.4542 | 13.15% |
| **RSI 40/60** | **20** | **95.00%** | **+$0.6891** | **12.11%** |
| confirm 1 | 15 | 93.33% | +$0.4542 | 13.15% |
| confidence 55 | 15 | 93.33% | +$0.4542 | 13.15% |
| regimes compressed,normal | 15 | 93.33% | +$0.4542 | 13.15% |

RSI 40/60 is the standout: more trades, *higher* winrate, higher PnL, lower
fee share. The tape ceiling is the other live lever but costs winrate
steadily. Stretch, confirmation and the confidence floor are not binding
here.

---

## 4. Round 2 — combining RSI and ADX

| Variant | Trades | Winrate | Net | Fee share | Trades/day |
|---|---|---|---|---|---|
| RSI 45/55 | 27 | 81.48% | +$0.2268 | 36.46% | 0.30 |
| **RSI 40/60 + ADX 28** | **25** | **88.00%** | **+$0.5097** | **18.97%** | **0.28** |
| RSI 40/60 + ADX 35 | 29 | 86.21% | +$0.4840 | 22.69% | 0.32 |
| RSI 42/58 + ADX 30 | 32 | 78.12% | +$0.0340 | 82.01% | 0.36 |
| RSI 40/60 + breach 0 + ADX 30 | 26 | 84.62% | +$0.3319 | 27.37% | 0.29 |

A clear cliff: pushing past RSI 40/60 + ADX 28 buys trades but the fee
share explodes (82% at 42/58+30) because each added trade is marginal and
the fixed 0.04% round trip eats the whole edge.

---

## 5. Out of sample — this is the part that decides

A dial chosen on one window proves nothing. Both candidates were run on
two windows they never saw, against the untouched baseline on the same
windows:

| Config | Window | Trades | Winrate | Net | Fee share |
|---|---|---|---|---|---|
| **RSI 40/60 + ADX 28** | 90d, offset 0 | 25 | 88.00% | +$0.5097 | 18.97% |
| **RSI 40/60 + ADX 28** | 90d, offset 90 | 24 | 87.50% | **+$0.4166** | 22.70% |
| **RSI 40/60 + ADX 28** | 90d, offset 180 | 21 | 85.71% | +$0.3732 | 24.14% |
| **RSI 40/60 + ADX 28** | 300d | 79 | 86.08% | **+$1.2043** | 25.65% |
| baseline | 90d, offset 90 | 11 | 72.73% | **−$0.1803** | — |
| baseline | 90d, offset 180 | 14 | 85.71% | +$0.2410 | 24.69% |
| baseline | 300d | 45 | 82.22% | +$0.1422 | 61.30% |

The candidate is better on **every** window: +75% trades and roughly 8.5x
the net PnL over 300 days, higher winrate, and a far lower fee share
(25.65% vs 61.30%). On the 90d/offset-90 window the baseline **loses
money** while the candidate makes +$0.4166 at 87.50%.

RSI 40/60 alone was also validated and **rejected**: 95% in sample, but
80.00% / **−$0.0045** on offset 90, and 85.48% / +$0.7775 over 300d. Its
in-sample winrate was window-specific; the ADX 28 companion is what makes
it robust.

---

## 6. Fee share is arithmetic, not a dial

Fee share is fixed-cost over gross:

```
fee share ≈ 0.04% / (TP x WR - SL x (1 - WR))
```

At 3:1 that is 19.2% at 88% winrate, 23.4% at 85.7%, 13.2% at 93.3%. So the
candidate sits right on the 20% mark in sample and drifts to ~23-26% on
windows with a slightly lower winrate. **No admission change fixes this** —
more trades at a fixed fee share can only come from a higher winrate, and
the winrate is what the dials already spend. The lever is the maker rate:
at 0.01% per leg the same book sits near 5%, and that is a venue tier, not
a strategy change.

---

## 7. What ships

| Knob | Value |
|---|---|
| `AEGIS_ANALYSIS_TIMEFRAME_XRPUSD_SWING` | `1h` |
| `AEGIS_XRP_SWING_REGIMES` | `all` (the gate cuts 15 → 5 at 1h) |
| `AEGIS_XRP_SWING_MAX_ADX` | `28` |
| `AEGIS_XRP_SWING_RSI_BUY` / `_SELL` | `40` / `60` |
| `AEGIS_MIN_RR_XRPUSD` | `0.2` — scoped, so other symbols keep 1.5/2.0 |
| `AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING` | `60` |
| `AEGIS_SWING_GOOD_CONF` / `_CONV_CONF` / `_INST_CONF` | `60` / `70` / `85` |
| `AEGIS_XRP_SWING_TP_PCT` / `_SL_PCT` | `0.0040` / `0.0120` |
| `AEGIS_XRP_SWING_GUARD_LEVERAGE` | `12` |

`AEGIS_MIN_RR` is now resolved per symbol (`AEGIS_MIN_RR_<SYMBOL>` via
`config/symbol_env.py`), because the sub-1R geometry needs a 0.2 floor
while every other symbol must keep its 1.5/2.0. Without that, the global
2.0 default would have rejected every 0.333R trade and the live book would
have produced **zero** trades while the backtest showed 25.

**Known side effect to revisit:** the three SWING confidence tiers are
process-global (`decision/verdict_engine.py` has no symbol parameter), so
60/70/85 applies to every SWING symbol, not just XRP. That is safe while
XRP is the only armed cell; before arming DOGE or ETH SWING, either scope
those keys per symbol or restore 75/82/90.

---

## 8. Next

1. **Fix or delete the confirmation seam.** `AEGIS_REVERSION_CONFIRM_BARS`
   is read at `decision/decision_engine.py:682` but does not affect this
   path. Either wire it into the reversion authority or remove it, so the
   book is not credited with a gate it does not have.
2. **Range Fade at 1h.** It fires zero times; either find the rule that
   blocks it (breach/RSI/ADX combination) or accept a one-strategy book at
   1h rather than claiming two.
3. **Push ADX 28 → 30 on the 300-day window only** to see whether the
   0.32 trades/day tier survives; in-sample it already looked like the
   cliff edge.
4. **Fee-rate work** (0.01%/leg) to take fee share from ~23% to ~5% with no
   strategy change.
5. **Paper week** on the shipped config before real money, watching that
   1h bars arrive with the staleness budget the new resolution implies.

---

## 9. Reproduce

```bash
bash tools/xrp_1h_frequency_sweep.sh     # round 1, one dial at a time
bash tools/xrp_1h_knob_liveness.sh       # proves each knob reaches the path
bash tools/xrp_1h_frequency_round2.sh    # RSI x ADX combinations
bash tools/xrp_1h_freq_validate.sh       # candidate + baseline, unseen windows
bash tools/xrp_1h_rsi_validate.sh        # RSI-only variant, rejected
```

Logs: `data/reports/xrp_1hf_*.log`, `xrp_1hk_*.log`, `xrp_1hr2_*.log`,
`xrp_1hv_*.log`, `xrp_1hrv_*.log`.
