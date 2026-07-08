"""
VWAP
"""

from __future__ import annotations

import pandas as pd


def vwap(candles):

    if not candles:
        return None

    df = pd.DataFrame(candles)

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