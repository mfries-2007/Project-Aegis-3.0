"""Benchmark the two window kernels that dominate what is left.

NOT the items another session already owns (walk-forward folds, engine
warm-up gating). These are two pure numeric kernels:

  1. swing_detector._side_agg — builds a (n-3, 3) strided view and
     reduces it, 4x per candle, on a 1500-candle window.
  2. numpy_engine._rolling_full — builds a (n-14, 14) strided view and
     means it, 3x per indicator call.

A strided view over a window of THREE elements is pathological: the
reduction cannot vectorise because consecutive outputs overlap almost
completely, so it re-reads memory n times. For a fixed small window the
answer is three shifted element-wise maxima instead. That one shipped
(2026-10-03) after verify_swing_detector.py showed it bit-exact on all
four real symbols, seven window sizes and five edge sizes.

The rolling MEAN had the opposite problem -- a window of 14 is large
enough that the prefix-sum identity appears to apply. IT DID NOT
SHIP. It is 18-32x faster and bit-identical on real BTC candles, but
2.98e-09 off on synthetic series, and test_adx_tail_window.py pins
that path to EXACT equality with the full-series path. Both kernels
are benchmarked here so the reverted one stays measurable rather than
becoming folklore.

Usage: python -X utf8 -m tools.bench_window_kernels
"""

import time

import numpy as np


def side_agg_current(values, size, side):
    """What swing_detector._side_agg does today."""
    n = values.shape[0]
    windows = np.lib.stride_tricks.sliding_window_view(values, size)
    best = windows.max(axis=1) if side == "left" else windows.min(axis=1)
    if side == "left":
        out = np.full(n, np.nan)
        out[size:] = best[: n - size]
    else:
        out = np.full(n, np.nan)
        out[: n - size] = best[1 : n - size + 1]
    return out


def side_agg_shifted(values, size, side, fn):
    """Same aggregate from `size` shifted element-wise passes.

    left : out[i]  aggregates values[i-size .. i-1]   -> shifts k=1..size
    right: out[i]  aggregates values[i+1 .. i+size]   -> agg[i+1], where
           agg[j] aggregates values[j .. j+size-1]    -> shifts k=0..size-1
    """
    n = values.shape[0]
    out = np.full(n, np.nan)
    if side == "left":
        # out[i] = aggregate of values[i-size .. i-1]: shifts k=1..size
        # ONLY. Seeding with k=0 (values[i]) would include the wrong
        # element and make it [i-size, i].
        agg = None
        for k in range(1, size + 1):
            shifted = np.full(n, np.nan)
            if n - k > 0:
                shifted[k:] = values[: n - k]
            agg = shifted if agg is None else fn(agg, shifted)
        # agg[i] already IS the aggregate of [i-size, i-1]; writing
        # agg[:n-size] into out[size:] would shift it by `size` and
        # silently fill the first `size` real entries with NaN.
        out[size:] = agg[size:]
        return out

    agg = values.astype(np.float64, copy=True)
    for k in range(1, size):
        shifted = np.full(n, np.nan)
        if n - k > 0:
            shifted[: n - k] = values[k:]
        agg = fn(agg, shifted)
    out[: n - size] = agg[1 : n - size + 1]
    return out


def rolling_mean_current(values, period):
    n = values.shape[0]
    out = np.full(n, np.nan)
    if n >= period:
        view = np.lib.stride_tricks.sliding_window_view(values, period)
        out[period - 1:] = view.mean(axis=1)
    return out


def rolling_mean_cumsum(values, period):
    n = values.shape[0]
    out = np.full(n, np.nan)
    if n >= period:
        cs = np.cumsum(values)
        out[period - 1:] = (cs[period - 1:] - np.concatenate(
            ([0.0], cs[: n - period])
        )) / period
    return out


def timeit(fn, *args, reps=200):
    fn(*args)
    started = time.perf_counter()
    for _ in range(reps):
        fn(*args)
    return (time.perf_counter() - started) / reps * 1000.0


def main():
    rng = np.random.default_rng(5)
    n = 1500
    highs = rng.random(n) * 50000.0 + 40000.0
    lows = highs - rng.random(n) * 200.0

    print(f"window n={n}, reps=200\n")
    print("1. swing_detector._side_agg (3-wide window, both sides)")
    a = timeit(side_agg_current, highs, 3, "left")
    b = timeit(side_agg_shifted, highs, 3, "left", np.fmax)
    print(f"   max, left  current {a:7.3f} ms   shifted {b:7.3f} ms   "
          f"({a / b:5.2f}x)")
    ref = side_agg_current(highs, 3, "left")
    got = side_agg_shifted(highs, 3, "left", np.fmax)
    same = np.array_equal(
        np.nan_to_num(ref, nan=-1.0), np.nan_to_num(got, nan=-1.0))
    print(f"   bit-identical: {same}")

    a2 = timeit(side_agg_current, lows, 3, "right")
    b2 = timeit(side_agg_shifted, lows, 3, "right", np.fmin)
    ref2 = side_agg_current(lows, 3, "right")
    got2 = side_agg_shifted(lows, 3, "right", np.fmin)
    same2 = np.array_equal(
        np.nan_to_num(ref2, nan=-1.0), np.nan_to_num(got2, nan=-1.0))
    print(f"   min, right current {a2:7.3f} ms   shifted {b2:7.3f} ms   "
          f"({a2 / b2:5.2f}x)  bit-identical: {same2}")
    a = (a + a2) / 2.0
    b = (b + b2) / 2.0

    print("\n2. numpy_engine._rolling_full (14-wide mean)")
    # The kernel is fed DM/TR/DX values (ADX scale 0-100), NOT prices.
    # Cumsum error scales with the magnitude of the inputs, so the
    # 1e-9 contract has to be checked at the scale it actually runs at.
    dm = rng.random(n) * 400.0
    dx = rng.random(n) * 100.0
    for label, series in (("price-scale", highs), ("DM scale", dm),
                          ("DX scale", dx)):
        c = timeit(rolling_mean_current, series, 14)
        d = timeit(rolling_mean_cumsum, series, 14)
        ca = rolling_mean_current(series, 14)
        cb = rolling_mean_cumsum(series, 14)
        finite = np.isfinite(ca)
        worst = float(np.max(np.abs(ca[finite] - cb[finite])))
        verdict = "within 1e-9" if worst < 1e-9 else "EXCEEDS 1e-9"
        print(f"   {label:12s} current {c:6.3f} ms  cumsum {d:6.3f} ms "
              f"({c / d:5.2f}x)  diff {worst:.2e}  {verdict}")
        if label == "DX scale":
            c, d = timeit(rolling_mean_current, series, 14), \
                timeit(rolling_mean_cumsum, series, 14)

    print("\nper-candle cost at 5123 candles (4 side_aggs + 3 rolling_fulls)")
    old = (a * 4 + c * 3) * 5123 / 1000.0
    new = (b * 4 + d * 3) * 5123 / 1000.0
    print(f"   current  {old:8.1f} s")
    print(f"   new      {new:8.1f} s")
    print(f"   saved    {old - new:8.1f} s  ({old / new:.2f}x)")


if __name__ == "__main__":
    main()
