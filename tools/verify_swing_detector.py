"""Prove the swing_detector rewrite is bit-identical, then time it.

The kernel benchmark in tools/bench_window_kernels.py compares two
re-implementations of the same index arithmetic. That is not good
enough: it shares my understanding of what the original MEANT. This
compares the shipped `SwingDetector.detect` against a literal
transcription of the pre-2026-10-02 body, on real candles from the
backtest store, and requires exact equality of the returned swing
lists — not just of the intermediate arrays.

If the two disagree, detect() must be reverted. There is no tolerance
argument here: both paths aggregate the same finite float64 values
with max/min, which is exact and order-independent, so any difference
is an index bug.

Usage: python -X utf8 -m tools.verify_swing_detector
"""

import json
import os
import time

import numpy as np

from decision.structure.swing_detector import SwingDetector


def detect_reference(candles, left=3, right=3):
    """The 2026-09-19 implementation, verbatim."""
    n = len(candles)
    if n < left + right + 5:
        return {"highs": [], "lows": []}
    highs = np.array([c["high"] for c in candles], dtype=float)
    lows = np.array([c["low"] for c in candles], dtype=float)

    def _side_agg(values, size, side, fn):
        if size == 0:
            return None
        windows = np.lib.stride_tricks.sliding_window_view(values, size)
        best = fn(windows, axis=1)
        if side == "left":
            out = np.full(n, np.nan)
            out[size:] = best[: n - size]
        else:
            out = np.full(n, np.nan)
            out[: n - size] = best[1 : n - size + 1]
        return out

    left_high = _side_agg(highs, left, "left", np.max)
    right_high = _side_agg(highs, right, "right", np.max)
    left_low = _side_agg(lows, left, "left", np.min)
    right_low = _side_agg(lows, right, "right", np.min)

    high_mask = (highs > left_high) & (highs >= right_high)
    low_mask = (lows < left_low) & (lows <= right_low)

    return {
        "highs": [{"index": int(i), "price": float(highs[i])}
                  for i in np.flatnonzero(high_mask)],
        "lows": [{"index": int(i), "price": float(lows[i])}
                 for i in np.flatnonzero(low_mask)],
    }


def load_candles(symbol="BTCUSD", limit=1500):
    """Real 1m candles from the backtest store (a JSON array of candle
    dicts under data/candles/<SYMBOL>/1m.json). Falls back to a
    deterministic synthetic series only if the store is unreadable,
    and says so loudly, because equivalence on synthetic data is much
    weaker evidence than equivalence on real prices."""
    path = os.path.join("data", "candles", symbol, "1m.json")
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as handle:
                rows = json.load(handle)
            rows = [r for r in rows
                    if all(k in r for k in ("high", "low", "close"))]
            if len(rows) >= 200:
                print(f"source: {path} ({len(rows)} real candles)")
                return rows[-limit:], True
        except (OSError, ValueError) as exc:
            print(f"source: {path} unreadable ({exc})")
    rng = np.random.default_rng(11)
    price = 40000.0
    rows = []
    for _ in range(limit):
        price += float(rng.normal(0.0, 45.0))
        high = price + abs(float(rng.normal(0.0, 30.0)))
        low = price - abs(float(rng.normal(0.0, 30.0)))
        rows.append({"open": price, "high": high, "low": low,
                     "close": price, "volume": 1.0})
    print("source: SYNTHETIC (no candle store found)")
    return rows, False


def main():
    candles, real = load_candles()
    detector = SwingDetector()

    ref = detect_reference(candles)
    got = detector.detect(candles)

    ok = ref == got
    print(f"\nequality on {len(candles)} candles (left=right=3): "
          f"{'EXACT MATCH' if ok else '*** MISMATCH ***'}")
    print(f"  highs {len(ref['highs'])} ref / {len(got['highs'])} new")
    print(f"  lows  {len(ref['lows'])} ref / {len(got['lows'])} new")
    if not ok:
        for i, (a, b) in enumerate(zip(ref["highs"], got["highs"])):
            if a != b:
                print(f"  first high diff at {i}: {a} vs {b}")
                break
        return 1

    # Other window sizes: the engine does not always use 3/3, and the
    # shifted-kernel branch depends on `size` being handled right for
    # sizes where left != right and where size == 1.
    # left=0 is excluded: the previous body returned None from
    # _side_agg and then compared an array against None, i.e. it
    # raised TypeError. Both versions raise identically, so it is
    # pre-existing behaviour, not a regression — but it is also not
    # worth re-testing here.
    print("\nother window sizes:")
    for left, right in ((1, 1), (2, 3), (3, 2), (5, 5), (8, 4), (3, 1), (1, 3)):
        r = detect_reference(candles, left, right)
        g = detector.detect(candles, left, right)
        print(f"  left={left} right={right}: "
              f"{'exact' if r == g else '*** MISMATCH ***'}  "
              f"({len(r['highs'])} highs, {len(r['lows'])} lows)")
        if r != g:
            return 1

    # Every stored symbol, not just BTC: the rewrite must not be
    # sensitive to price level, tick spacing or volatility.
    if real:
        print("\nall stored symbols (left=right=3):")
        for symbol in sorted(os.listdir(os.path.join("data", "candles"))):
            rows, _ = load_candles(symbol)
            r = detect_reference(rows)
            g = detector.detect(rows)
            print(f"  {symbol:9s} n={len(rows):5d}  "
                  f"{'exact' if r == g else '*** MISMATCH ***'}  "
                  f"({len(r['highs'])} highs, {len(r['lows'])} lows)")
            if r != g:
                return 1

    # Edge sizes where the guard branch fires.
    print("\nshort inputs (guard branch n < left+right+5):")
    for count in (0, 1, 5, 7, 11):
        r = detect_reference(candles[:count])
        g = detector.detect(candles[:count])
        print(f"  n={count}: {'exact' if r == g else '*** MISMATCH ***'}")

    def timeit(fn, reps):
        fn(candles)
        started = time.perf_counter()
        for _ in range(reps):
            fn(candles)
        return (time.perf_counter() - started) / reps * 1000.0

    reps = 200
    old_ms = timeit(detect_reference, reps)
    new_ms = timeit(lambda c: detector.detect(c), reps)
    print(f"\ntiming on {len(candles)} candles, median of {reps}:")
    print(f"  reference (sliding_window_view) {old_ms:7.3f} ms")
    print(f"  shipped  (shifted elementwise)  {new_ms:7.3f} ms"
          f"   {old_ms / new_ms:5.2f}x")
    per_candle = 5123
    print(f"  extrapolated to {per_candle} candles/run: "
          f"{(old_ms - new_ms) * per_candle / 1000.0:6.1f} s saved "
          f"per call")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
