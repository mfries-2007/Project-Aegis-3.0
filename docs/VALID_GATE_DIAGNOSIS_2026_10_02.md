# P1 — The valid gate: why `valid` is False on ~99% of live ticks

**Date:** 2026-10-02
**Tool:** `tools/valid_gate_diagnosis.py` (new — measures the real decision path)
**Verdict:** the confidence floors are **not** the bottleneck. They reject **zero** signals.

---

## The question

`decision/decision_engine.py:567` forces `side = "WAIT"` whenever the
strategy result reports `valid is False`:

```python
if strategy.get("valid") is False:
    FUNNEL["gate_strategy_invalid_late"] += 1
    side = "WAIT"
```

Until that is answered the live system structurally cannot trade, and no
amount of confidence tuning helps.

---

## Why the existing FUNNEL cannot answer it

`decision/decision_engine.py` already counts `gate_strategy_invalid_late`.
That is the count *after* the strategy layer finished, so it cannot
separate "the strategy never fired" from "it fired and the floor
rejected it" from "it fired and the regime gate rejected it". Those three
have completely different fixes.

`tools/valid_gate_diagnosis.py` attributes every strategy signal to exactly
one of five buckets, reading the **real** decision path rather than
re-running a synthetic strategy sweep.

### Two measurement traps this tool hit (both cost real time)

1. **`analyze()` returns a wrapper**, not the analysis dict:
   `{"price", "indicators", "analysis", "decision", "snapshot"}`.
   Passing that wrapper to `StrategyEngine.evaluate` makes
   `analysis["trade_mode"]` missing, so `mode_disabled` silently matches
   nothing and every retired strategy looks alive. This produced a false
   "3 disabled strategies are running" finding, which was verified against
   `is_strategy_enabled()` directly and found to be a tool bug.

2. **Signal names carry a symbol prefix** (`BTC ADX Pullback`) while the
   roster is keyed by base name (`ADX Pullback`). Comparing them directly
   makes every strategy look SILENT when it merely fired.

Both are documented in the tool so the next reader does not repeat them.

---

## MEASURED RESULT

317 ticks per symbol, 2,000 candles, stride 6, real `analyze()` path.

### BTCUSD SWING — 2,536 strategy signals

| bucket | count | share |
|---|---:|---:|
| `strategy_no_setup` | 2,104 | **83.0%** |
| `regime_gate` | 387 | 15.3% |
| `confidence_floor` | **0** | **0.0%** |
| `valid_survived` | 45 | 1.8% |
| `strategy_never_ran` | 0 | 0.0% |
| `others` | 0 | 0.0% |

### ETHUSD SWING — 2,219 strategy signals

| bucket | count | share |
|---|---:|---:|
| `strategy_no_setup` | 1,753 | **79.0%** |
| `regime_gate` | 430 | 19.4% |
| `confidence_floor` | **0** | **0.0%** |
| `valid_survived` | 36 | 1.6% |
| `strategy_never_ran` | 0 | 0.0% |
| `others` | 0 | 0.0% |

---

## The answer

**The confidence floors reject nothing. Not "almost nothing" — zero, on
both symbols, across every strategy.**

The 99%+ `not_valid` figure decomposes into two causes, and neither is a
confidence problem:

1. **83% / 79% — `strategy_no_setup`.** The strategy correctly reports
   there is no setup:
   - `No breakout detected` (290 BTC / 283 ETH)
   - `Inside the Donchian channel` (274 BTC)
   - `No BOS` (182 BTC / 171 ETH)
   - `Trend continuation` (117 BTC / 122 ETH)
   - `Range structure not detected` (73 BTC / 60 ETH)

   This is **correct behaviour**, not a bug. A trend strategy on a random
   tick should say nothing. Treating it as a defect means tuning a system
   that is already calibrated.

2. **15% / 19% — `regime_gate`.** Real rejections, and **highly
   concentrated**. This is where the actionable finding is.

---

## Actionable findings

### F1 — VWAP Reversion is structurally mismatched to SWING (both symbols)

| symbol | attempts | survived | regime-killed | kill rate |
|---|---:|---:|---:|---:|
| BTCUSD SWING | 249 | 13 | **236** | **95%** |
| ETHUSD SWING | 262 | 10 | **252** | **96%** |

It accounts for **61% of all regime-gate kills on BTC and 59% on ETH**. It
is a mean-reversion strategy; the regime gate kills it in trending and
transition states, which is the correct verdict — it is simply in the
wrong roster. It is already mode-disabled for the four reversion *ports*
on BTC SWING but `VWAP Reversion` itself was not added to that list.

**Recommendation:** add `VWAP Reversion` to `mode_disabled["SWING"]` for
BTCUSD and ETHUSD, matching the treatment the four ports already got.

### F2 — ADX Pullback is 100% regime-killed on SWING

BTC: 40 attempts, 0 survived, 40 regime-killed.
ETH: 50 attempts, 0 survived, 50 regime-killed.

A **100% kill rate across 90 signals** is not a tuning problem — the
strategy cannot ever trade SWING as configured. Note this contradicts the
P2 claim that "ADX Pullback on ETH swing (n=18, PF 1.36)" is a survivor:
those 18 trades cannot be coming from the current SWING roster state, and
that number should be treated as stale until a clean re-run.

### F3 — What actually survives

Only two strategies produce valid candidates, and one dominates:

| strategy | BTC survived | ETH survived |
|---|---:|---:|
| **FVG** | **17** | **17** |
| CHOCH | 5 | 4 |
| Donchian Breakout | 2 | 0 |
| VWAP Reversion | 13 | 10 |
| Range | 8 | 5 |
| ADX Pullback | 0 | 0 |

FVG supplies **38% of BTC's and 47% of ETH's** surviving signals from
only 3–4% of the attempts — the highest conversion rate in the roster by a
wide margin.

---

## What this means for the rest of the plan

- **Do not tune confidence floors.** They are not rejecting anything.
  Moving a 70 to a 65 changes zero decisions on this evidence.
- **The `valid` gate is not a bug.** 83% "no setup" is what a correct
  technical strategy does on a tick with no setup.
- The real constraint is the **roster composition**, not the gate: two
  strategies are structurally unable to trade SWING (F1, F2), and one
  carries the roster (F3).

## Reproduce

```bash
python -X utf8 -m tools.valid_gate_diagnosis --symbol BTCUSD --mode SWING \
    --candles 2000 --stride 6
python -X utf8 -m tools.valid_gate_diagnosis --symbol ETHUSD --mode SWING \
    --candles 2000 --stride 6
```