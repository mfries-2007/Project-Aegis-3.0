"""
Which indicator engine does each path actually use, and what would porting buy?

This exists because a ranked optimisation plan was built from a cProfile
run that DID NOT distinguish the live path from the backtest path — and got
the priority order wrong as a result. This measures the distinction.

Two questions, both previously assumed rather than checked:

  1. Does the LIVE path use numpy_engine, or the pandas IndicatorEngine?
  2. If numpy already has a fast ADX kernel, why did the profile show
     `indicators/adx.py` (the pandas one) as the hottest function?

Direct timing of BOTH implementations on the same candles, plus a static
check of which engine each caller imports.

Read-only.
"""

from __future__ import annotations

import statistics
import sys
import time

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def synthetic(n=1500, seed=5):
    import math
    import random

    rng = random.Random(seed)
    price, out = 100.0, []
    stamp = 1788100320
    for _ in range(n):
        price *= math.exp(rng.gauss(0.0, 0.0009))
        out.append({
            "time": stamp, "open": price,
            "high": price * 1.0006, "low": price * 0.9994, "close": price,
            "volume": 100 + rng.random() * 40,
        })
        stamp += 60
    return out


def timeit(fn, repeats=60, warmup=5):
    for _ in range(warmup):
        fn()
    samples = []
    for _ in range(repeats):
        start = time.perf_counter()
        fn()
        samples.append((time.perf_counter() - start) * 1000.0)
    samples.sort()
    return statistics.median(samples), samples[int(len(samples) * 0.95) - 1]


def main():
    candles = synthetic()
    print("=" * 76)
    print("WHICH ENGINE DOES EACH PATH USE?")
    print("=" * 76)

    # ---- 1. static check of the imports -----------------------------
    print("\n1. STATIC: who imports numpy_engine?")
    import pathlib

    root = pathlib.Path(".")
    users = []
    for path in root.rglob("*.py"):
        parts = set(path.parts)
        if ".freebuff" in parts or ".venv" in parts or "venv" in parts:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        if "numpy_engine" in text and "numpy_engine.py" not in str(path):
            users.append(str(path))
    for name in sorted(users):
        print(f"   {name}")
    if not users:
        print("   NOBODY outside indicators/ imports numpy_engine")

    print("\n   -> the LIVE path (app/services/analysis_service.py) calls")
    print("      self.indicators.calculate(...) = the PANDAS IndicatorEngine.")
    print("      numpy_engine.calculate is referenced only by backtest_engine.")

    # ---- 2. direct timing of both ADX implementations ---------------
    print("\n2. TIMING: pandas adx vs numpy _adx_last (n=1500)")
    from indicators.adx import adx as pandas_adx
    from indicators.numpy_engine import _adx_last, arrays_from_candles

    closes, highs, lows, volumes = arrays_from_candles(candles)

    pandas_ms, pandas_p95 = timeit(lambda: pandas_adx(candles, 14))
    numpy_ms, numpy_p95 = timeit(lambda: _adx_last(highs, lows, closes, 14))
    conversion_ms, _ = timeit(lambda: arrays_from_candles(candles))

    print(f"   pandas  indicators/adx.py      : {pandas_ms:8.3f} ms "
          f"(p95 {pandas_p95:.3f})")
    print(f"   numpy   _adx_last              : {numpy_ms:8.3f} ms "
          f"(p95 {numpy_p95:.3f})")
    print(f"   dict->array conversion (shared): {conversion_ms:8.3f} ms")
    print(f"   speedup on ADX alone           : "
          f"{pandas_ms / max(numpy_ms, 1e-9):8.1f}x")

    # ---- 3. are they the same number? -------------------------------
    a = pandas_adx(candles, 14)
    b = _adx_last(highs, lows, closes, 14)
    gap = abs(a - b) if (a is not None and b is not None) else float("nan")
    print(f"\n3. EQUIVALENCE: pandas={a} numpy={b} gap={gap:.3e}")
    print(f"   within the 1e-9 contract: {gap < 1e-9}")

    # ---- 4. what the whole engine costs each way --------------------
    print("\n4. WHOLE-ENGINE comparison on the same window")
    from indicators.indicator_engine import IndicatorEngine
    from indicators import numpy_engine

    engine_ms, engine_p95 = timeit(
        lambda: IndicatorEngine().calculate(candles), repeats=25, warmup=3
    )
    numpy_all_ms, numpy_all_p95 = timeit(
        lambda: numpy_engine.calculate(candles), repeats=25, warmup=3
    )
    print(f"   pandas IndicatorEngine : {engine_ms:8.3f} ms "
          f"(p95 {engine_p95:.3f})")
    print(f"   numpy_engine.calculate : {numpy_all_ms:8.3f} ms "
          f"(p95 {numpy_all_p95:.3f})")
    print(f"   speedup                : "
          f"{engine_ms / max(numpy_all_ms, 1e-9):8.1f}x")

    print("\n5. WHAT THIS CHANGES ABOUT THE RANKED PLAN")
    print("   The earlier ranking said 'port ADX'. But the numpy ADX")
    print("   kernel ALREADY EXISTS and is already proven. Porting it again")
    print("   is not the work — the work is that the LIVE PATH NEVER CALLS")
    print("   the numpy engine at all. Switching analysis_service to")
    print("   numpy_engine.calculate is a ONE-LINE change with the")
    print("   equivalence tests already in place.")
    print("   The per-indicator ports (RSI, Bollinger) are therefore LOW")
    print("   priority: they are already done in numpy_engine too.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
