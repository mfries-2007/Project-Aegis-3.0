"""Controlled A/B of the EWM change, inside ONE process.

Why this exists: two wall-clock profiles of the same 6k-candle slice
gave 208.8s and 246.3s — but the machine had FOUR competing python
processes and the load differed between the runs, so the second number
was mostly contention, not code. Comparing two processes tells you
about the machine; comparing two variants in one process tells you
about the code.

Both variants run back to back on the SAME candles, and the order is
alternated so a warm-up bias cannot favour whichever ran first.

Usage: python -X utf8 -m tools.ab_ewm --candles 6000 --symbol BTCUSD
"""

import argparse
import statistics
import time

import numpy as np


def scalar_loop_ewm(values, span):
    """The pre-2026-10-02 implementation, verbatim."""
    values = np.asarray(values, dtype=float)
    if values.shape[0] == 0:
        return None
    alpha = 2.0 / (span + 1.0)
    out = np.empty_like(values)
    out[0] = values[0]
    prev = out[0]
    for i in range(1, values.shape[0]):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return out


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--candles", type=int, default=6000)
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--reps", type=int, default=3)
    args = parser.parse_args()

    from indicators import numpy_engine
    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print("no candles")
        return 1
    candles = candles[-args.candles:]

    fast = numpy_engine._ewm_series
    slow = scalar_loop_ewm

    # Same process, same candles: swap only the EWM implementation.
    timings = {"loop": [], "lfilter": []}
    for rep in range(args.reps):
        # Alternate order so neither variant always runs on a cold cache.
        order = ("loop", "lfilter") if rep % 2 == 0 else ("lfilter", "loop")
        for name in order:
            numpy_engine._ewm_series = slow if name == "loop" else fast
            started = time.perf_counter()
            numpy_engine.calculate(candles)
            elapsed = time.perf_counter() - started
            timings[name].append(elapsed)
            print(f"  rep {rep} {name:8s} {elapsed * 1000:8.1f} ms")

    numpy_engine._ewm_series = fast

    print(f"\n{args.candles} candles, {args.reps} reps, "
          f"{args.symbol} {args.mode}\n")
    for name in ("loop", "lfilter"):
        best = min(timings[name])
        med = statistics.median(timings[name])
        print(f"  {name:8s} best {best * 1000:8.1f} ms   "
              f"median {med * 1000:8.1f} ms")
    speedup = (statistics.median(timings["loop"])
               / statistics.median(timings["lfilter"]))
    print(f"\n  speedup on calculate(): {speedup:.2f}x")


if __name__ == "__main__":
    main()
