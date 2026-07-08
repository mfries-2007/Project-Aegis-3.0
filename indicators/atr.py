"""
Average True Range
"""

from __future__ import annotations

import pandas as pd


def atr(candles, period=14):

    if len(candles) < period + 1:
        return None

    df = pd.DataFrame(candles)

    high = df["high"]
    low = df["low"]
    close = df["close"]

    prev_close = close.shift(1)

    tr = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)

    return float(
        tr.rolling(period).mean().iloc[-1]
    )