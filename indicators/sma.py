from indicators.utils import close_series


def sma(
    candles,
    period=20,
):

    closes = close_series(candles)

    if len(closes) < period:
        return None

    return float(
        closes.rolling(period).mean().iloc[-1]
    )