from indicators.utils import close_series


def ema(
    candles,
    period=20,
):

    closes = close_series(candles)

    if len(closes) < period:
        return None

    return float(
        closes.ewm(
            span=period,
            adjust=False,
        ).mean().iloc[-1]
    )