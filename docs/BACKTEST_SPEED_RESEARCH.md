# Backtest speed: diagnosis, fixes, and the vectorization roadmap

**Operator target (2026-10-01):** one leg ≈ 15 min for ~150k candles.
**Round 7 reality:** BTC swing burned **1h45m for 133,689 candles
(~22 candles/sec)** and produced 18 trades — then died before ETH
swing finished. This doc is the full why, what was fixed, and what the
next levers are.

---

## 1. Why round 7 was slow (measured, not guessed)

`tools/profile_backtest_slice.py` (cProfile, 3k-candle slices, file
attribution) ranked the thieves:

| Thief | Cost of 75s slice | Root cause |
|---|---|---|
| HTF + 1m dict→numpy re-extraction (`arrays_from_candles`/`fromiter`) | 9.7s | The 1500-candle window slides by ONE dict per candle, but all 1500 dicts were reconverted to float arrays every candle |
| ADX Pullback Wilder smoothing | 11.9s | pandas `Series(...).ewm(...)` machinery built 3× per candle for one scalar |
| Swing detection | 9.2s | `SwingDetector.detect` ran TWICE per candle (analysis service + structure engine) on identical candles |
| Filesystem stat/reads | 2.7s | `open_paper_positions()` read the paper-trades file on EVERY `decide()`; learning artifact caches stat'ed per call |
| **Wall-clock nondeterminism** | correctness bug | `SessionEngine` read `datetime.now()` per decision — a backtest crossing real midnight flipped ASIA→LONDON mid-run and silently shifted confidence |

And the root cause of BOTH the slowness and the BTC regression:

**The backtest ran the SHARED 12-class roster, not the per-symbol
moulds.** `DecisionEngine` built `StrategyEngine()` with no symbol, so
every leg re-moulded params per candle but never rebuilt the class
list — the per-symbol strategy files (strategy/btc/*, strategy/eth/*,
the tuned moulds, the new ports) never ran in ANY backtest. Round 7's
BTC swing traded shared-class code (18 trades, WR 22.2%, PF 0.35) —
that's why BTC "started losing money" while round 6 looked good. Fees
were exonerated (−2.66 of −8.18; the loss was wrong strategy code, 14
stop-outs vs 4 TPs).

## 2. What was fixed (all exact-semantics, verified)

1. **Roster follows symbol** — `StrategyEngine.evaluate` rebuilds the
   class list when the resolved symbol changes (stateless rebuild,
   cheap). Backtests and live both run per-symbol moulds now.
2. **Swing reuse** — detection runs once per candle in the analysis
   service and is handed to the structure/liquidity engines.
3. **numpy ewm kernels** — `numpy_engine`'s `_ema_last`/`_macd_last`
   replaced pandas chains (identity pinned at 1e-9 by
   tests/test_indicator_numpy_equiv.py).
4. **Wilder smoothing via scipy.signal.lfilter** — the
   `ewm(alpha=1/p, adjust=False)` recursion IS the IIR filter
   `lfilter([a],[1,-(1-a)])`; bit-identical to pandas (asserted
   element-for-element), C loop instead of Series machinery. JIT is
   still banned (numba's typing machinery retained ~1.2 GB on the
   2026-09-24 run).
5. **mtime-keyed caches** — paper positions and learning artifacts are
   re-read only when the file actually changes (backtests read once;
   live stays fresh).
6. **Session from the candle** — `SessionEngine.calculate(ts)` derives
   the session from the candle's own timestamp; `decide()` passes the
   candle's time. Two identical backtest runs now produce byte-identical
   decision signatures (was: run crossing midnight ≠ run not crossing).
7. **Zero-copy window arrays** — `SeriesCalculator` exposes its archive
   arrays; the analysis service attaches `analysis["window_arrays"]`
   (numpy SLICES, no copy) and ADX Pullback consumes them instead of
   re-extracting from dicts. Identical floats, same dicts.

## 3. Measured effect

Round 8 legs (2026-10-01, ~135k candles each): **26–32 min per leg**
(vs 1h45m) with fixes 1–6 live; fix 7 landed mid-round. Post-round
slice benchmarks (tools/bench_backtest_slice.py) give the per-leg
projection table; byte-identical signature on repeated runs proves
determinism.

## 4. What GitHub's state of the art says (researched 2026-10-01)

- **vectorbt (polakowo/vectorbt)** — the canonical vectorized engine:
  compute the ENTIRE signal series as boolean arrays over the full
  dataset once, then simulate. Its lesson for AEGIS is the hybrid
  pattern: keep the event loop for position/fee/partial-exit realism,
  but push everything stateless into precomputed series (what
  SeriesCalculator does for 1m; extend to the HTF aggregates).
- **backtesting.py (kernc)** — fast single-symbol framework; uses
  array views + a single OHLC array pass. Confirms the window-slice
  approach (fix 7) is the standard technique.
- **Hudson & Thames vectorized tutorial** — precompute indicator
  matrices, then the backtest is just array indexing. Same direction.
- **Recurring warning across repos:** full vectorization of an
  event-driven engine (fees per fill, partial exits, trailing stops)
  silently changes results. AEGIS's geometry seam (strategy-owned
  SL/TP), partial-profit Donchian tune, and fee model are exactly the
  logic that vectorizers get wrong — hence hybrid, not rewrite.

## 5. Next levers (ranked, to reach 15 min/150k)

1. **HTF incremental state** — 5m/15m aggregates change only in the
   edge bucket per candle; maintain running EMA/RSI state at the HTF
   scale instead of recomputing over the aggregate window each candle
   (the last O(n) per candle cost).
2. **Decision-chain short-circuit audit** — most candles die at cheap
   gates; order the gates so the cheapest reject first (regime/confidence
   floors before structure engines). Profile again after lever 1.
3. **Parallel legs** — the 4 legs are independent processes already;
   running BTC pair and ETH pair concurrently halves wall time IF the
   machine has free cores (the overlap-guard incident says: never two
   ROUNDS, but legs within one round are safe to parallelize in pairs).
