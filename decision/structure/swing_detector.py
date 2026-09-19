"""
Swing High / Swing Low Detector

Vectorized (2026-09-19): strict swing highs/lows via two sliding
max/min comparisons instead of the O(n x (left+right)) Python loop.
Same definition (a swing high at i means no candle in [i-left, i-1]
has high >= candles[i].high and none in [i+1, i+right] has high >
candles[i].high; mirrored for lows), same result shape.
"""

import numpy as np


class SwingDetector:

    def detect(

        self,

        candles,

        left=3,

        right=3,

    ):

        n = len(candles)

        if n < left + right + 5:

            return {

                "highs": [],

                "lows": [],

            }

        # listcomp (not fromiter): avoids a Python generator frame
        # per element at the numpy C boundary.
        highs = np.array([c["high"] for c in candles], dtype=float)
        lows = np.array([c["low"] for c in candles], dtype=float)

        # Sliding max of the LEFT window (strictly before i) and RIGHT
        # window (strictly after i), computed with strided views.
        # Highs aggregate with max (reject condition is "any left high
        # >= high"); lows aggregate with min (reject condition is
        # "any left low <= low").
        def _side_agg(values, size, side, fn):
            if size == 0:
                return None
            windows = np.lib.stride_tricks.sliding_window_view(values, size)
            best = fn(windows, axis=1)
            if side == "left":
                # best[k] covers [k, k+size-1]; candle i needs the
                # aggregate of [i-size, i-1] -> best[i-size]
                out = np.full(n, np.nan)
                out[size:] = best[: n - size]
            else:
                # candle i needs the aggregate of [i+1, i+size]
                # -> best[i+1]
                out = np.full(n, np.nan)
                out[: n - size] = best[1 : n - size + 1]
            return out

        left_high = _side_agg(highs, left, "left", np.max)
        right_high = _side_agg(highs, right, "right", np.max)
        left_low = _side_agg(lows, left, "left", np.min)
        right_low = _side_agg(lows, right, "right", np.min)

        # NaN comparisons are False, so warm-up/edge windows drop out
        # naturally — no isnan guard needed.
        high_mask = (highs > left_high) & (highs >= right_high)
        low_mask = (lows < left_low) & (lows <= right_low)

        swing_highs = [
            {"index": int(i), "price": float(highs[i])}
            for i in np.flatnonzero(high_mask)
        ]
        swing_lows = [
            {"index": int(i), "price": float(lows[i])}
            for i in np.flatnonzero(low_mask)
        ]

        return {

            "highs": swing_highs,

            "lows": swing_lows,

        }