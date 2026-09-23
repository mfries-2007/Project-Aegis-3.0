"""
Average True Range

Numpy kernel (2026-09-23): the original built a pandas DataFrame per
call — per SCALP/SWING decision that was the dominant residue after the
5m/15m aggregates were threaded through (731+ calls/run, ~0.5 ms of
DataFrame construction each). TR = max(high-low, |high-prev_close|,
|low-prev_close|) as array ops; the ATR is the SMA of the last
`period` TRs — exactly the original `tr.rolling(period).mean().iloc[-1]`.
Equivalence is pinned by the numpy/series/pandas indicator suites
(test_indicator_numpy_equiv.py, test_series_equivalence.py).
"""

from __future__ import annotations

import numpy as np


def atr(candles, period=14):

    if len(candles) < period + 1:
        return None

    try:
        highs = np.fromiter(
            (c["high"] for c in candles), dtype=float, count=len(candles)
        )
        lows = np.fromiter(
            (c["low"] for c in candles), dtype=float, count=len(candles)
        )
        closes = np.fromiter(
            (c["close"] for c in candles), dtype=float, count=len(candles)
        )
    except (KeyError, TypeError, ValueError):
        return None

    prev_close = closes[:-1]

    tr = np.maximum.reduce(
        (
            highs[1:] - lows[1:],
            np.abs(highs[1:] - prev_close),
            np.abs(lows[1:] - prev_close),
        )
    )

    if tr.shape[0] < period:
        return None

    return float(tr[-period:].mean())