"""
Momentum
"""

from __future__ import annotations

import pandas as pd

from indicators.utils import candle_frame


def momentum(candles, period=10):

    if len(candles) < period + 1:
        return None

    df = candle_frame(candles)

    close = df["close"]

    return float(
        close.iloc[-1] -
        close.iloc[-period]
    )