import pandas as pd

from indicators.utils import close_series


def rsi(
    candles,
    period=14,
):

    closes = close_series(candles)

    if len(closes) < period + 1:
        return None

    delta = closes.diff()

    gain = delta.clip(lower=0)

    loss = -delta.clip(upper=0)

    avg_gain = gain.rolling(period).mean()

    avg_loss = loss.rolling(period).mean()

    rs = avg_gain / avg_loss

    value = 100 - (100 / (1 + rs))

    return float(value.iloc[-1])