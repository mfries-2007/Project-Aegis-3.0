"""
Indicator Utilities
"""

from __future__ import annotations

import pandas as pd


def close_series(candles):

    if not candles:
        return pd.Series(dtype=float)

    closes = []

    for candle in candles:

        if isinstance(candle, dict):

            closes.append(float(candle["close"]))

        else:

            closes.append(float(candle.close))

    return pd.Series(closes)