"""
Bollinger Bands
"""

from __future__ import annotations

import pandas as pd

from indicators.utils import candle_frame


def bollinger(candles, period=20):

    if len(candles) < period:
        return None

    df = candle_frame(candles)

    close = df["close"]

    sma = close.rolling(period).mean()

    std = close.rolling(period).std()

    upper = sma + 2 * std
    lower = sma - 2 * std

    return {

        "upper": float(upper.iloc[-1]),
        "middle": float(sma.iloc[-1]),
        "lower": float(lower.iloc[-1]),

    }