from indicators.utils import close_series


def macd(candles):

    closes = close_series(candles)

    if len(closes) < 35:
        return None

    ema12 = closes.ewm(
        span=12,
        adjust=False,
    ).mean()

    ema26 = closes.ewm(
        span=26,
        adjust=False,
    ).mean()

    macd_line = ema12 - ema26

    signal = macd_line.ewm(
        span=9,
        adjust=False,
    ).mean()

    histogram = macd_line - signal

    return {
        "macd": float(macd_line.iloc[-1]),
        "signal": float(signal.iloc[-1]),
        "histogram": float(histogram.iloc[-1]),
        "histogram_prev": float(histogram.iloc[-2]),
    }