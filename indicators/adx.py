"""
ADX
"""

from __future__ import annotations

import pandas as pd

from indicators.utils import candle_frame


def adx(candles, period=14):

    if len(candles) < period * 2:
        return None

    df = candle_frame(candles)

    high = df["high"]
    low = df["low"]
    close = df["close"]

    plus_dm = high.diff()

    minus_dm = -low.diff()

    plus_dm[plus_dm < 0] = 0

    minus_dm[minus_dm < 0] = 0

    tr = pd.concat(
        [
            high - low,
            (high - close.shift()).abs(),
            (low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)

    atr = tr.rolling(period).mean()

    plus_di = 100 * (
        plus_dm.rolling(period).mean() / atr
    )

    minus_di = 100 * (
        minus_dm.rolling(period).mean() / atr
    )

    dx = (
        (plus_di - minus_di).abs()
        /
        (plus_di + minus_di)
    ) * 100

    return float(
        dx.rolling(period).mean().iloc[-1]
    )