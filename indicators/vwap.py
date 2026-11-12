"""
VWAP
"""

from __future__ import annotations

import pandas as pd

from indicators.utils import candle_frame


def vwap(candles):

    if not candles:
        return None

    df = candle_frame(candles)

    tp = (
        df["high"] +
        df["low"] +
        df["close"]
    ) / 3

    volume = df["volume"]

    return float(
        (tp * volume).sum() /
        volume.sum()
    )