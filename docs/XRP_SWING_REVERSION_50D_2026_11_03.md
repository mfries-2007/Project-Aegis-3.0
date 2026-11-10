# XRPUSD SWING reversion — 50-day verdict (2026-11-03)

Registered round: `tools/xrp_swing_reversion_10d.py` (reversion roster, 1m
walk-forward OOS, 10-day non-overlapping slices at offsets 0/10/20/30/40).

## What changed before measuring

Three defects were found while preparing this round. All three had been
distorting every earlier "reversion" result.

1. **The roster knob was dead.** `AEGIS_RESEARCH_STRATEGIES` was documented
   in `config/strategy_config.py` but never read. `is_strategy_enabled()`
   consulted only the static per-symbol config, so a round that registered
   the reversion roster still evaluated every class and the trend-only
   static list decided what traded. Measured: the first "reversion" 10-day
   round reported four trades — Channel Breakout, Order Block, Donchian —
   i.e. it measured the trend book and labelled it reversion.
   Fixed in `config/strategy_config.py` (`research_roster()`), normalised
   through `base_strategy_name` so either the bare or the symbol-prefixed
   form matches.

2. **Research rounds wrote into the live trade ledger.** The round built a
   `DecisionEngine`, which opened `data/aegis.db`; synthetic trades landed
   in the same `trades` table live performance reads, and the round could
   abort with `sqlite3.OperationalError: disk I/O error` while the app held
   the WAL (measured twice). The round now points `TradeDatabase.DB_PATH`
   at `data/research/aegis_research.db`.

3. **Regime was only a penalty, never a refusal.** `ReversionAuthority`
   subtracted points for a trending tape but let a large enough stretch
   buy admission anyway. Added `AEGIS_REVERSION_MAX_ADX` (hard veto,
   default off) plus an enforcement gate in `decision_engine`
   (`gate_reversion_tape_veto`), and funnel counters
   (`reversion_applicable`, `reversion_tape_veto`, ADX seen) so a zero
   count is distinguishable from "the authority never ran".

Measured consequence of (3): across 207 reversion evaluations the highest
ADX seen was **19.97**. These setups only fire in chop, so the tape veto
never binds — regime is not the binding constraint and the knob stays off
by default.

## Fee arithmetic (the actual constraint)

Round trip is 0.118% of notional for this cell (`rest@1.00/taker`). The 1m
ATR is ~0.053% of price, so at a 6×ATR stop 1R is ~0.32% and the fee costs
~0.37R per round trip. Break-even winrate for a `t` target multiple is

    WR* = (stop + fee) / (t*stop + stop)

At 6×ATR with `t = 0.33`: WR* = 82%. The round's floor clamps the target
to the 0.45% fee wall, which moves WR* to ~81.6%.

## Results (reversion roster, floor 45, 1m, 10-day OOS slices)

### Target 0.33R / stop 6×ATR — fee-doomed

| window | trades | WR | PF | net PnL (bal 100) | fee share of move |
|---|---|---|---|---|---|
| 10d off0 | 23 | 78.26% | 0.988 | −0.0149 | 115% |

Gross edge was +0.041R/trade; the fee costs 0.076R/trade. The winrate was
almost exactly the fee-inclusive break-even, and the book still lost.

### Target 0.5R / stop 6×ATR — positive on one window only

| window | trades | WR | PF | net PnL | fee share |
|---|---|---|---|---|---|
| 10d off0 | 19 | 73.68% | 1.209 | +0.264 | 41% |

Not carried to 50 days: the stop-9 sibling below showed how badly a single
10-day window generalises.

### Target 0.5R / stop 9×ATR — the candidate, full 50 days

| window | trades | WR | PF | net PnL | fee share |
|---|---|---|---|---|---|
| off0  | 11 | 81.82% | 2.10 | +0.523 | 11.4% |
| off10 | 14 | 42.86% | 0.35 | −1.209 | 7.1% |
| off20 | 17 | 58.82% | 0.66 | −0.523 | 24.9% |
| off30 | 11 | 81.82% | 2.03 | +0.441 | 6.3% |
| off40 | 10 | 50.00% | 0.54 | −0.431 | 6.7% |
| **50d** | **63** | **61.90%** | **~0.8** | **−1.199** | ~11% |

The 81.8% window and the 42.9% window are adjacent ten-day slices of the
same configuration. The winrate is not a property of the strategy; it is a
property of which fortnight you look at.

Also measured: 0.5R / stop 7.5×ATR on off0 — 12 trades, 75.0% WR,
PF 1.476, +0.319. Same shape, same in-sample fragility.

## Verdict

**75% winrate with the current XRP 1m reversion engines is not supported.**
Across 50 days of out-of-sample slices the best geometry lands at 61.9% WR
and −1.2R net. Every configuration that looked good on the tuning window
looked bad on the next one, and the mechanism is arithmetic rather than bad
luck: the fixed 0.118% round trip is a large share of a 1m move, so the
geometry that survives fees is the geometry that wins less often.

The score floor is not a lever here — floors of 45 and 60 produced
identical trade sets, because every admitted setup already scored ≥60.

## What would actually move the number (not yet tested)

- A stretch **minimum** (e.g. displacement ≥ 2.0 ATR), not a score floor:
  the score is dominated by RSI extremity, so a deep, quiet stretch and a
  shallow, exhausted one land in the same tier.
- A longer horizon (5m/15m bars): the same edge in a bigger move makes the
  fixed fee smaller relative to R, which is the one lever the arithmetic
  rewards.
- A different family entirely (trend continuation with a fee-clearing
  target), rather than fitting reversion parameters per fortnight.

## Reproduce

```
AEGIS_SWING_TP_R_XRPUSD=0.5 AEGIS_SWING_STOP_ATR_MULT_XRPUSD=9.0 \
AEGIS_MIN_RR=0.2 AEGIS_REVERSION_MIN_SCORE=45 \
python tools/xrp_swing_reversion_10d.py 10 <offset>
```

Logs: `data/reports/xrp_rev_st9_off*.log`,
`data/reports/xrp_rev_tp50*.log`, `data/reports/xrp_rev_s0.log`.
Tests: `tests/test_reversion_tape_veto.py`.
