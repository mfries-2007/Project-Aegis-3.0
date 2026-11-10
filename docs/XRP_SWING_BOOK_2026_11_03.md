# XRPUSD SWING — one symbol, one mode, two strategies

**Date:** 2026-11-03 (revised after out-of-sample measurement)
**Scope:** XRPUSD, SWING only. Two strategies. Maker-only both legs.
100x venue cap. Size ladder 10 lots until a $5 balance, 40 lots after.
**Targets:** winrate > 75%, fee share < 20% (design < 10%), net PnL ≥ $4
per six days from a $1 balance.

---

## 0. Verdict first

**Do not go live yet.** The book is built, wired, and measurable, but
the entry signal has **no edge above its own random-walk baseline** in
every window tested outside the one six-day sample that inspired it.
Two of the three targets are also mathematically incompatible with the
other operator constraints — the proof is in §3.

What is genuinely finished: the structure the brief asked for
(`strategy/xrp_swing/`, `filters/xrp_swing/`), a maker-only account
harness that models the real money path, and the three silent blockers
that were eating every candidate. What is not finished: a positive
expectancy.

---

## 1. What exists now

### `strategy/xrp_swing/` — the two strategies (entry selection)

| File | Strategy | What admits a trade |
|---|---|---|
| `vwap_stretch.py` | **Swing VWAP Reversion** | Price ≥ 1.5–2.0 ATR from session VWAP **and** RSI at an extreme **and** ADX below the tape ceiling |
| `range_fade.py` | **Swing Range Reversion** | Close beyond a Bollinger band by ≥ 0.10 ATR **and** RSI extreme **and** flat tape |
| `roster.py` | Roster | Registers exactly these two for `XRPUSD` / `SWING` |
| `__init__.py` | Package | Exports both |

The two share one geometry on purpose, so the book is judged as one
system rather than argued per cell. They differ only in the evidence
that admits a trade: a slow drift from VWAP versus a fast flush through
a band.

### `filters/xrp_swing/admission.py` — the admission policy

One place for every rule that decides whether a signal may be opened:

1. **Fee share** — maker/maker is 0.04% round trip; `fee_share()` prices
   any target against it, with `MAX_FEE_SHARE = 20%` and
   `TARGET_FEE_SHARE = 10%`.
2. **Fee economics** — `honest_tp_floor()` = 0.04% / 0.25 = **0.16%**,
   the maker-priced version of the engine's taker-priced 0.472%.
3. **Liquidation distance** — `max_stop_pct()` = half the margin
   distance at the *effective* leverage (0.50% at 100x).
4. **Tape** — never fade a directional move (ADX ceiling).
5. **Location** — a shallow stretch is noise, not an edge.
6. **Size ladder** — `lots_for_balance()`: 10 lots under $5, 40 at/above.
7. **Affordability** — `max_affordable_lots()` at the account's margin.

### Harness

`tools/xrp_swing_sixday.py [days] [offset_days]` — simulates the
*account*, not the signal: notional = lots × 1 XRP × price, margin at
100x, 0.02% per maker leg, the operator's lot ladder, and a refusal rule
for any trade whose stop sits beyond half the margin distance.

`tools/_exit_audit.py [days]` — prints the geometry each trade actually
carried and the rule that closed it. This is the tool that found the
defect in §2.

Round drivers: `tools/xrp_swing_frontier.sh` (geometry frontier),
`tools/xrp_swing_15m_sweep.sh`, `tools/xrp_swing_validate30.sh`.

---

## 2. Three blockers found and removed

### 2.1 The strategy's geometry is not what trades (found 2026-11-03)

The first frontier sweep returned **byte-identical** results for targets
of 0.25%, 0.30% and 0.40% — 11 trades, 27.27%, identical PnL. A target
that does not change the outcome never reached the position.

`tools/_exit_audit.py` showed why:

```
 TP cell 0.40%  ->  traded stop 0.66/0.83/0.99%,  traded TP 1.20-2.48%
```

In SWING the engine derives exits from
`decision/risk/swing_geometry.py` (`TP = SWING_TP_R × risk`, currently
**2.5R**), not from the strategy's `structural_tl/tp`. The strategies
control **entry selection only**; the geometry is engine-owned. That is
a defensible design, but it means the exit knobs are:

```
AEGIS_SWING_TP_R_<SYMBOL>           target / stop ratio
AEGIS_SWING_STOP_ATR_MULT_<SYMBOL>  stop as a multiple of ATR
```

Verified: `TP_R 0.33 / ATR 1.3` produces 0.54–0.64% stops with
0.18–0.21% targets. `tools/xrp_swing_frontier.sh` was corrected and now
drives these knobs; the old version would have kept re-measuring one
fixed book.

### 2.2 A taker-priced target floor was killing every TP ≤ 0.45%

`decision/decision_engine.py::_target_distance_floor` derived its minimum
target assuming a **taker exit at maker-fill probability 0**:
`0.118% / 0.25 = 0.472%`. Every configuration with a target under 0.472%
produced **zero trades** — rejected by `gate_tp_distance_floor`, not by
the market, while the funnel made it look like the strategy never fired.

This book rests both legs (maker/maker, fill probability 1.0), so its
real round trip is 0.04% and the same budget gives **0.16%**. Registered
as `AEGIS_TP_FLOOR_XRPUSD=0.0016` and exposed as `honest_tp_floor()`.

### 2.3 The admission fee bar forbids targets under 0.20%

`MAX_FEE_SHARE = 20%` with a 0.04% round trip means any target below
0.20% is refused *by our own filter*. The 0.16% cell therefore measured
**0 trades** — correctly, and it is the arithmetic that makes the
75% winrate target unreachable (§3).

---

## 3. Why the targets cannot all hold (the arithmetic)

Three requirements, each reasonable alone:

| Requirement | Implies |
|---|---|
| 75% winrate | stop ≥ 3 × target (driftless baseline `SL/(TP+SL)`) |
| fee share < 10% | target ≥ 0.40% |
| survive 100x | stop ≤ ~0.50% (1.00% of price *is* the margin) |

Substituting: a 0.40% target needs a 1.20% stop for a 75% baseline, and
at 100x a 1.20% stop is **past the liquidation**. The position cannot
reach its stop — the liquidation is the exit. So at 100x you may have
any **two** of the three:

| Choice | Geometry | Baseline | Fee share |
|---|---|---|---|
| Keep 75% WR + 100x | TP 0.17% / SL 0.50% | 75.2% | **22.6%** (over bar) |
| Keep fee ≤10% + 100x | TP 0.40% / SL 0.46% | 53.5% | 10.0% |
| Keep 75% WR + fee ≤10% | TP 0.40% / SL 1.20% | 75.0% | 10.0% ← needs ≤ 40x |

The third row is the only one that satisfies all three, and it is a
**leverage** decision, not a strategy decision: posting 25% of the
account as margin brings the effective leverage to ~40x, which leaves
room for a 1.2% stop.

Separately, the PnL bar: 10 lots of XRP at ~$1.25 is **$12.55 notional**,
so $4 of profit in six days is **32% of notional** — roughly 53 clean
full-target wins without a single loss. The ladder only moves to 40 lots
*after* the balance reaches $5, which is itself the missing $4. At 40
lots the same trade list would have produced ≈ $3.7.

---

## 4. The measurements (all on real XRP data)

### 4.1 The six-day sample that started it (1m)

| TP | SL | baseline | trades | winrate | net | fee share |
|---|---|---|---|---|---|---|
| 0.50% | 1.50% | 75.0% | 30 | 86.67% | +$0.72 | 17.3% |
| **0.60%** | **1.60%** | **72.7%** | **29** | **86.21%** | **+$0.93** | **13.6%** |
| 0.50% | 2.00% | 80.0% | 29 | 89.66% | +$0.73 | 16.8% |
| 1.00% | 1.20% | 54.5% | 19 | 63.16% | +$0.37 | 20.6% |

This is where "86% winrate" came from. It did not survive.

### 4.2 Out-of-sample, two non-overlapping 30-day 1m windows

Same 0.60%/1.60% configuration:

| Window | trades | winrate | break-even | net |
|---|---|---|---|---|
| 30d #1 | — | **67.86%** | 72.7% | −$0.95 |
| 30d #2 | — | **69.00%** | 72.7% | ≈ −$0.95 |

Both **below break-even**, both losing ~95% of the account. The six-day
86% was one sample, not a property of the system.

### 4.3 SWING on 15m over 30 days (5 geometry cells)

| TP | SL | baseline | trades | winrate | net | fee share |
|---|---|---|---|---|---|---|
| 0.60% | 0.90% | 60.0% | 16 | 62.50% | −$0.013 | 118% |
| 0.60% | 1.20% | 66.7% | 16 | 62.50% | −$0.287 | ∞ |
| 1.20% | 1.80% | 60.0% | 13 | 46.15% | −$0.790 | ∞ |
| 1.50% | 2.25% | 60.0% | 13 | 46.15% | −$0.856 | ∞ |
| 2.00% | 3.00% | 60.0% | 8 | 25.00% | −$0.984 | ∞ |

Best cell sits **2.5 points above** its baseline on 16 trades — noise,
and still negative because fee share is 118% of gross.

### 4.4 The 75%-baseline cell, driven through the real knobs

`TP_R 0.33 / STOP_ATR 1.3`, 30 days, 15m, maker/maker, 100x, 10 lots:

```
trades        = 18          (0.60/day)
win_rate      = 66.67%      baseline 75.2%
total_fees    = $0.0871
net_pnl       = -$0.4705    (balance $1.00 -> $0.5295)
```

Measured winrate is **8.5 points below** its own baseline. The signal is
not merely edge-less; on this month it is actively worse than a coin
flip with the same geometry.

---

## 5. What is done vs what is next

### Done

- [x] One symbol, one mode, exactly two strategies, in their own folder.
- [x] Dedicated `filters/xrp_swing/` admission policy (fee, liquidation,
      tape, location, size, affordability).
- [x] Maker-only both legs in the harness and the cost model
      (`rest`/`rest`, fill probability 1.0), 100x, and the operator's
      10 → 40 lot ladder.
- [x] An account harness that models the money path, not just the signal.
- [x] Three silent blockers found, explained and removed: the taker-priced
      target floor, the venue-cap leverage guard, and the fact that SWING
      exits come from `swing_geometry.py` rather than the strategies.
- [x] The incompatibility of the three targets proved arithmetically.

### Next — in the order that unblocks the most

1. **Settle the leverage/winrate choice.** Pick row 1, 2 or 3 of §3.
   Row 3 (effective ~40x, TP 0.40% / SL 1.20%) is the only one that can
   satisfy all three targets; every other row knowingly violates one.
   This is an operator decision and nothing downstream is worth doing
   until it is made.
2. **Find an entry edge, or accept none exists.** Every window measured
   came in at or below its geometry baseline. That is the signature of a
   signal with no predictive content on 1m/15m XRP. Options, in order of
   cheapness:
   - test the same book on **1h and 4h** (5,794 15m bars exist; 1h too),
     where reversion to a session mean is a different physical claim;
   - condition entries on **volatility regime** (BB-width percentile)
     rather than ADX alone, and measure per-regime winrate;
   - require a **rejection wick** or a lower-timeframe confirmation
     before admitting a fade, which is a genuine information addition
     rather than another threshold.
3. **Measure the edge with enough samples to decide.** At 0.6 trades/day,
   a 60-day window yields ~36 trades. That is too few to separate a 3-point
   edge from noise (needs ~600). Build the multi-window harness before
   believing or rejecting anything.
4. **Maker-fill reality check.** The harness fills every rest at
   probability 1.0. Re-run at 0.5–0.7 with the timeout-to-taker path: a
   resting entry that is never touched is a missed trade, and one the
   market crosses is a taker fill at 0.05%, which doubles the fee.
5. **Only then live wiring:** confirm the app's autopilot picks up
   `strategy/xrp_swing/roster.py`, apply the geometry env block below, and
   run a paper-accrual week before real money.

### Configuration when an edge exists (NOT armed — measured negative)

```bash
# Geometry (engine-owned in SWING)
AEGIS_SWING_TP_R_XRPUSD=0.33
AEGIS_SWING_STOP_ATR_MULT_XRPUSD=1.3
# Fee floor priced for a maker/maker book
AEGIS_TP_FLOOR_XRPUSD=0.0016
# Entry selection
AEGIS_XRP_SWING_RESOLUTION=15m
AEGIS_XRP_SWING_MIN_STRETCH=1.5
AEGIS_XRP_SWING_MAX_ADX=25
# Maker only, both legs
AEGIS_BACKTEST_ENTRY_LEG=rest
AEGIS_BACKTEST_EXIT_LEG=rest
AEGIS_MAKER_FILL_PROBABILITY=1.0
```

These are deliberately **not** in `.env`. Arming a book measured at
−47% over 30 days would spend the $1 account to prove a result already
known.
