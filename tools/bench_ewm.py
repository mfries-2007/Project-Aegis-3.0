"""A/B the EWM recursion: scalar carry loop vs scipy.signal.lfilter.

2026-10-02. The BTC SWING profile named `_ewm` as the #1 self-time
(15.6s of a 208s 6k-candle slice). The candidate fix was to hand the
recursion to lfilter, which runs the same two-coefficient IIR in C.
This measures the swap honestly at the sizes that actually occur:
the 1m window (~1500) and the 5m/15m aggregates (~300 / ~100).

Usage: python -m tools.bench_ewm [--reps 300]
"""

import argparse
import time

import numpy as np
from scipy.signal import lfilter


def loop_ewm(values, span):
    alpha = 2.0 / (span + 1.0)
    out = np.empty_like(values)
    out[0] = values[0]
    prev = out[0]
    for i in range(1, values.shape[0]):
        prev = values[i] * alpha + prev * (1.0 - alpha)
        out[i] = prev
    return out


def fl_ewm(values, span):
    alpha = 2.0 / (span + 1.0)
    return lfilter(
        [alpha],
        [1.0, -(1.0 - alpha)],
        values,
        zi=np.array([(1.0 - alpha) * values[0]]),
    )[0]


def fl_ewm_cached(values, span, cache):
    """lfilter with the coefficient arrays built once per (span).

    lfilter validates and converts b/a on every call; for a 300-element
    array that validation is a real fraction of the work.
    """
    key = span
    pair = cache.get(key)
    if pair is None:
        alpha = 2.0 / (span + 1.0)
        pair = (
            np.array([alpha]),
            np.array([1.0, -(1.0 - alpha)]),
        )
        cache[key] = pair
    b, a = pair
    return lfilter(
        b, a, values, zi=np.array([(1.0 - alpha_of(span)) * values[0]])
    )[0]


def alpha_of(span):
    return 2.0 / (span + 1.0)


def bench(fn, arrays, reps):
    started = time.perf_counter()
    for _ in range(reps):
        for values, span in arrays:
            fn(values, span)
    return time.perf_counter() - started


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--reps", type=int, default=300)
    args = parser.parse_args()

    rng = np.random.default_rng(11)
    # Sizes the engine actually calls: 1m window, 5m and 15m aggregates.
    sizes = [(1500, 20), (1500, 50), (1500, 12), (1500, 26),
             (300, 20), (300, 12), (100, 20), (100, 12)]
    arrays = [
        (rng.standard_normal(n) * 100.0 + 5000.0, span) for n, span in sizes
    ]

    cache = {}
    # Warm both so import/JIT costs are outside the measurement.
    loop_ewm(arrays[0][0], 20)
    fl_ewm(arrays[0][0], 20)

    t_loop = bench(loop_ewm, arrays, args.reps)
    t_fl = bench(fl_ewm, arrays, args.reps)
    t_cached = bench(
        lambda v, s: fl_ewm_cached(v, s, cache), arrays, args.reps
    )

    print(f"{args.reps} reps x {len(arrays)} (n, span) pairs\n")
    print(f"  scalar loop      {t_loop:7.3f}s")
    print(f"  lfilter         {t_fl:7.3f}s   ({t_loop / t_fl:5.2f}x vs loop)")
    print(
        f"  lfilter (cached){t_cached:7.3f}s   "
        f"({t_loop / t_cached:5.2f}x vs loop)"
    )

    worst = 0.0
    for values, span in arrays:
        a = loop_ewm(values, span)
        b = fl_ewm(values, span)
        worst = max(worst, float(np.max(np.abs(a - b))))
    print(f"\n  max abs diff loop vs lfilter: {worst:.3e}")


if __name__ == "__main__":
    main()
