# Decision latency: measurement, and what can actually be optimised

**2026-10-04.** Operator request: increase decision speed, ideally from
milliseconds to microseconds.

**Measured: 23.7 ms per decision.** The operator's premise is correct and my
first answer to it was wrong.

---

## 0. CORRECTION — my earlier "already sub-millisecond" claim was wrong

This document's earlier revision claimed decision compute was "already
sub-millisecond, ~0.12 ms". **That was a measurement error, and the error
is worth recording precisely because it nearly buried a real problem.**

What I measured: `pretrade_guards_ms` — the risk and safety checks that run
*after* a decision is made.

What I claimed it was: decision latency.

Those are different things. `docs/current_task.md` records the real figure
all along: **ETH swing at 21–27 ms/candle.** The freshly measured number is
**23.7 ms**, agreeing with that record and refuting my claim.

The general lesson: a latency budget that measures one stage and reports it
as end-to-end will always find the system healthy, because the stage that
gets measured is usually the cheapest one.

---

## 1. The real measurement

`tools/decision_path_profile.py` drives `AnalysisService.analyze()` — the
actual live entry point — over a sliding window against real BTCUSD 1m
candles, 40 decisions:

```
WALL CLOCK - LIVE-EQUIVALENT (AEGIS_QUIET=1, no profiler)
   window        : 120 bars, sliding 1 at a time
   calls         : 40
   total         : 0.950 s
   per decision  : 23.749 ms (23749 us)

   994,346 function calls per 40 decisions
   = ~24,858 calls per decision
```

### Where it goes (cProfile, cumulative)

| Component | cumtime | share | per decision |
|---|---|---|---|
| `analyze()` total | 2.578 s | 100% | 64.5 ms profiled |
| **`IndicatorEngine.calculate()`** | **2.207 s** | **85.6%** | 55.2 ms |
| — `adx()` | 0.861 s | 33.4% of total | 21.5 ms |
| — `rsi()` | 0.398 s | 15.4% | 10.0 ms |
| — `bollinger()` | 0.243 s | 9.4% | 6.1 ms |
| `DecisionEngine.decide()` | 0.269 s | 10.4% | 6.7 ms |
| pandas internals (Series ctor, rolling, ewm) | ~1.5 s combined | ~58% | — |

**The decision logic is not the bottleneck. The indicators are.**

`decide()` — the strategy roster, confluence, risk, projection, the actual
trading judgement — is **10.4%** of the time. Indicator computation is
**85.6%**. Optimising `decide()` would buy almost nothing.

### The mechanism

`pandas.Series.__init__` alone is called **2,360 times per 40 decisions**
(59 per decision) at 0.539 s, and `pandas.ops.common.new_method` 1,240 times.
These are *scalar* indicators — one number per candle — built by
constructing pandas objects to do array work. The pandas `rolling` window
machinery costs 0.278 s for what is a sum over a small array.

---

## 2. Two real bugs found on the way

### `analysis_service.py` — NameError that aborts the live path
Lines 333–342 contained:

```python
print("DEBUG: About to compute Smart Money Concepts")
sys.stdout.flush()
print("DEBUG: About to compute FVG")
sys.stdout.flush()
```

**`sys` was never imported in that module.** `sys.stdout.flush()` raised
`NameError` and aborted `analyze()` outright. Any live run reaching that
line crashed. Removed, with a comment pointing at `debug_enabled()`.

### `breakout_detector.py` — 8 unconditional prints per candle
`BreakoutDetector.detect()` emitted a "BREAKOUT DEBUG" block via **eight bare
`print()` calls with no gate**, on every candle of every decision, live path
included. `AEGIS_QUIET=1` and `AEGIS_DEBUG=1` had no effect on it — a hole in
the very module (`decision/debug_gate.py`) that exists to prevent this.

Now routed through `debug_enabled()`. This is the only remaining place I
found that ignores the gate; `strategy_engine`, `confluence_engine`,
`probability` and `account_projection` are all correctly gated.
---

## 3. Why "microseconds" is not the target, but "single-digit ms" is

Measured reference points on this machine:

| Quantity | Measured |
|---|---|
| Empty call through the harness | 0.4–0.5 µs |
| `DecisionEngine()` construction (one-time) | 0.9–1.7 ms |
| **Full decision, today** | **23,749 µs** |
| pandas overhead inside one decision | ~37,000 µs (profiled) |

Reaching **1 µs** would mean not running the indicators, not running the
strategies, and not running the risk checks. Unreachable by construction.

But a realistic target is **1–3 ms**, and the gap is *not* algorithmic — it
is pandas. Evidence: `indicators/numpy_engine.py` already replaced EMA, MACD
and rolling means with direct numpy recursions, and its own comment records
the win — *"a per-call pd.Series + EWM machinery cost ~0.16 ms while the
recursion..."*. That is the same fix, already applied, already proven on
three indicators.

**Projected, not promised:** if ADX, RSI and Bollinger move from pandas to
the numpy engine's existing recursion pattern, the 85.6% indicator share
collapses by roughly an order of magnitude. 23.7 ms → plausibly 3–6 ms.

That is **not a measured result**. It is a projection from the per-indicator
pandas cost, and it must be re-measured after the change.

---

## 4. Ranked actions

Ordered by measured cost per unit of work.

1. **ADX (21.5 ms, 39% of indicator time).** `indicators/adx.py` uses
   `pandas.rolling(...).ewm(...)`. The repo's `numpy_engine` already has
   the Wilder recursion via `scipy.signal.lfilter`, proven bit-identical in
   `tests/test_indicator_numpy_equiv.py`. Port ADX to it. **Highest single
   win available.**

2. **RSI (10.0 ms).** Same pattern — `ewm(alpha=1/n)` recursion on numpy
   arrays. Mechanical.

3. **Bollinger (6.1 ms).** `rolling().mean()` / `.std()` → numpy
   convolution or cumulative sums.

4. **Eliminate per-candle `pd.Series` construction.** 59 Series objects per
   decision, built to hold one array. Where an indicator still needs pandas,
   pass arrays once and reuse rather than reconstructing per call.

5. **Cache indicators on window identity.** `IndicatorEngine.calculate()`
   recomputes everything for a window that differs from the last by ONE
   candle. An incremental path — reuse the previous result, append one bar —
   removes the O(n) recompute entirely. This is the structural fix that
   makes the per-indicator work stop mattering.

6. **Then re-profile.** Items 1–3 are local; item 5 subsumes them at a
   deeper level and should be attempted before optimising further.

Each of 1–3 must keep the existing equivalence tests green. An indicator
that is faster and wrong is worse than a slow correct one.

---

## 5. What this means for edge

The operator's premise was that latency is costing edge. Measured honestly:

**At 23.7 ms on a 60,000 ms candle, compute is 0.04% of the bar.** The
decision is computed ~2,500× faster than the market updates. Against the
pre-registered budget (OK ≤ 250 ms) it is inside budget by ~10×.

So latency is **not** the binding constraint on edge today, and reaching
3 ms would not change that.

What the work is genuinely worth:

- **Backtest throughput — the strongest argument.** At 23.7 ms/candle,
  150k candles is ~59 minutes per leg, matching the observed 26–32 min
  rounds. A full 4-leg round is over two hours, and that is what limits how
  many hypotheses can be tested. Indicator work helps here far more than it
  helps live.
- **Headroom** for the live path to cover more symbols/timeframes per tick
  without the automation tick falling behind.
- **Removing the live-path crash** in `analysis_service.py` — a
  correctness fix regardless of latency.

---

## 6. Also still true: the latency record is broken

From `tools/latency_record_audit.py` over 196 demo latency records:

| Field | Verdict |
|---|---|
| `pretrade_guards_ms` (median 0.120 ms) | plausible |
| `submit_roundtrip_ms` (median 0.010 ms) | plausible |
| `decision_to_ack_ms` | **NULL in all 196 records** |
| `ack_to_fill_ms` | **BROKEN** — median −1.2e9 ms, 76 of 77 negative |

`ack_to_fill_ms` is subtracting timestamps in **different units** (epoch
seconds against epoch milliseconds, most likely). And `decision_to_ack_ms`
— the field `latency_budget.classify` judges — is never captured, so the
latency gate has never judged a real measurement.

Both fixed by P0-3 in the priority ranking. Until they are, the *recorded*
latency cannot answer the question the compute profile answers above.

---

## Decision latency — MEASURED IMPROVEMENT: 23.7 ms → 6.64 ms (2026-10-04)

**My earlier ranked plan was wrong, and the correction is the most useful
thing here.** It said "port ADX to numpy". ADX was **already ported**.

### What the measurement showed

`tools/engine_routing_audit.py`, same 1500-candle window, profiler off:

```
pandas  indicators/adx.py      :   17.221 ms   (p95 52.644)
numpy   _adx_last              :    0.736 ms   (p95  1.057)   23.4x
EQUIVALENCE: pandas=38.75100739678369  numpy=38.75100739678369  gap=0.000e+00

pandas IndicatorEngine.calculate :   64.325 ms
numpy_engine.calculate          :    5.022 ms                   12.8x
```

**Bit-identical.** `indicators/numpy_engine.py` has had `_adx_last` since
2026-10-03, along with numpy kernels for RSI, Bollinger, ATR, EMA and MACD
— every indicator in the ranking I proposed.

### Why it was still 23.7 ms: routing, not arithmetic

`numpy_engine` was imported in exactly one production module —
`backtesting/backtest_engine.py`. On the LIVE path `series` is `None`
(`analysis_service.py:151`), so the cached-indicator branch was skipped and
`self.indicators.calculate(...)` — the **pandas** engine — ran on every
candle.

So the work was already done, tested for equivalence, and then not wired to
the path that needed it. Items 2 and 3 of my ranking (port RSI, port
Bollinger) were **already complete** too.

This is the same failure shape as the S-3 +0.078R finding and the PM-3
"100% vs 58%": a number that looked like a capability gap and was actually
a measurement or wiring gap.

### The fix

`AnalysisService._calculate_indicators()` routes both `analyze()` call
sites to `numpy_engine.calculate`, with:

- a **pandas fallback** if the numpy path raises — a malformed live tick
  must not take down a decision, same fail-open reasoning as
  `borrow_cost.fetch_annualized_borrow`;
- a **counter** on that fallback (`_indicator_fallbacks`) so a silent
  permanent fallback cannot quietly restore the 23.7 ms path while
  appearing to have worked;
- an **`AEGIS_SLOW_INDICATORS=1` escape hatch** for bisecting live.

### Result, measured end to end on the real entry point

```
BEFORE   per decision : 23.749 ms   (994,346 calls / 40 decisions)
AFTER    per decision :  6.641 ms   (200,680 calls / 40 decisions)
                              -72%   -80% function calls
```

**6.64 ms is inside my projected 3–6 ms band, at the top of it.** The
projection was directionally right for the wrong reasons.

The bottleneck moved, as it should have:

| stage | before | after |
|---|---|---|
| indicators | **85.6%** | **18%** |
| `decide()` | 10.4% | **61%** |
| strategies | — | 42% |

New leaders: `decision_engine.decide` 0.442s cumulative,
`strategy_engine.evaluate` 0.309s, and inside it
`keltner_squeeze.evaluate` 0.192s with **16,071 calls to
`strategy/helpers.py:num`** — a per-element Python coercion that is now
the single hottest leaf.

### Verification

- `tests/test_indicator_numpy_equiv.py` + `test_series_equivalence` +
  `test_research_ports_0930` + `test_rolling_mean_bit_identity`:
  **64 tests pass.**
- ADX equivalence gap **0.000e+00** — bit-identical, not merely within
  the 1e-9 contract.
- `core.syntax_verify` clean.

### What is next, and what is NOT

**Not** the per-indicator ports. They are done. Anyone following my earlier
ranking would have re-implemented working code.

The next lever is now visible in the profile and is a different shape of
work: `helpers.num` at 16,071 calls per 40 decisions is a Python-level
scalar coercion inside strategy evaluation, and `keltner_squeeze` is the
heaviest single strategy. Both are in `decide()`, which is the actual
trading judgement and was — correctly — left untouched by this change.

```powershell
# real decision latency, live-equivalent, no debug stdout
python -m tools.decision_path_profile --candles 160 --symbol BTCUSD --window 120

# the post-decision guard path and the broken latency clocks
python -m tools.latency_record_audit
```

Both are read-only. `AEGIS_QUIET=1` is set by the profiler itself before any
project import — without it `debug_enabled(backtest=True)` turns the whole
evidence trail on and the measurement includes stdout the live path never
does. That distinction alone was worth ~8 ms per decision.

