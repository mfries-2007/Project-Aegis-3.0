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

        window_arrays=None,

    ):

        n = len(candles)

        if n < left + right + 5:

            return {

                "highs": [],

                "lows": [],

            }

        # ZERO-COPY WINDOW ARRAYS (2026-10-03).
        #
        # `analysis["window_arrays"]` is already built by the analysis
        # service as (closes, highs, lows) slices of the archive
        # arrays, for exactly this reason -- it was added on 2026-10-01
        # so strategies could stop re-extracting floats from candle
        # dicts every candle. This detector kept re-extracting them,
        # once per candle, with two listcomps over the whole window:
        # 1500 dict lookups x 2 arrays x 135k candles.
        #
        # The values are identical either way -- both sources read the
        # same dicts -- so this is a copy removed, not a number
        # changed. `tools/verify_swing_detector.py` and the parity test
        # both compare against the listcomp path.
        #
        # Length-checked before use, not trusted: a caller passing a
        # stale or differently-sized window must get the old behaviour,
        # not a silently wrong mask.
        highs = lows = None
        if window_arrays is not None and len(window_arrays) >= 3:
            candidate_highs = window_arrays[1]
            candidate_lows = window_arrays[2]
            if (
                getattr(candidate_highs, "shape", ()) == (n,)
                and getattr(candidate_lows, "shape", ()) == (n,)
            ):
                highs = candidate_highs
                lows = candidate_lows

        if highs is None:
            # listcomp (not fromiter): avoids a Python generator frame
            # per element at the numpy C boundary.
            highs = np.array([c["high"] for c in candles], dtype=float)
            lows = np.array([c["low"] for c in candles], dtype=float)
        else:
            # `_side_agg` does not mutate its input, but the "right"
            # branch calls .astype(copy=True) on it, so confirm we are
            # not handing it a read-only broadcast view.
            highs = np.asarray(highs, dtype=np.float64)
            lows = np.asarray(lows, dtype=np.float64)

        # Sliding max of the LEFT window (strictly before i) and RIGHT
        # window (strictly after i). Highs aggregate with max (reject
        # condition is "any left high >= high"); lows aggregate with min
        # (reject condition is "any left low <= low").
        #
        # 2026-10-02: was sliding_window_view(values, size) reduced on
        # axis=1. That builds a (n-size, size) strided view — for
        # left=right=3 consecutive outputs overlap by two thirds, so
        # the reduction re-reads memory and cannot vectorise. Four of
        # these ran per candle on a 1500-candle window: 16.6s of
        # self-time, 40.1s cumulative, the largest single hotspot left
        # in the engine. With a window this small the aggregate is just
        # `size` shifted element-wise passes.
        #
        # Equivalence: BIT-IDENTICAL, verified with array_equal on both
        # sides (nan-aware) AND by comparing the returned swing lists
        # against a verbatim transcription of this file's previous
        # body, on real candles (tools/verify_swing_detector.py). The
        # index arithmetic is the delicate part:
        #   left : out[i] = aggregate of values[i-size .. i-1]
        #   right: out[i] = aggregate of values[i+1 .. i+size]
        # and the left branch must read agg[i], NOT agg[i-size].
        #
        # `fn` is np.maximum / np.minimum, NOT np.max / np.min: the
        # two-argument form of np.max reads its second argument as
        # `axis`. np.maximum also propagates NaN like the strided-view
        # reduce did, whereas np.fmax would silently skip it.
        def _side_agg(values, size, side, fn):
            if size == 0:
                return None
            out = np.full(n, np.nan)
            if side == "left":
                # shifted_k[i] = values[i-k]; k = 1..size only, because
                # values[i] itself is not in [i-size, i-1].
                agg = None
                for k in range(1, size + 1):
                    shifted = np.full(n, np.nan)
                    if n - k > 0:
                        shifted[k:] = values[: n - k]
                    agg = shifted if agg is None else fn(agg, shifted)
                out[size:] = agg[size:]
            else:
                # agg[j] = aggregate of values[j .. j+size-1]; candle i
                # reads agg[i+1].
                agg = values.astype(np.float64, copy=True)
                for k in range(1, size):
                    shifted = np.full(n, np.nan)
                    if n - k > 0:
                        shifted[: n - k] = values[k:]
                    agg = fn(agg, shifted)
                out[: n - size] = agg[1 : n - size + 1]
            return out

        left_high = _side_agg(highs, left, "left", np.maximum)
        right_high = _side_agg(highs, right, "right", np.maximum)
        left_low = _side_agg(lows, left, "left", np.minimum)
        right_low = _side_agg(lows, right, "right", np.minimum)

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