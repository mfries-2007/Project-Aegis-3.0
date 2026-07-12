def momentum(ind):

    rsi = ind["rsi14"]
    macd = ind["macd"]

    if rsi is None or macd is None:
        return "NEUTRAL"

    hist = macd["histogram"]

    if hist > 0 and rsi >= 60:
        return "STRONG_BULLISH"

    if hist > 0:
        return "BULLISH"

    if hist < 0 and rsi <= 40:
        return "STRONG_BEARISH"

    if hist < 0:
        return "BEARISH"

    return "NEUTRAL"