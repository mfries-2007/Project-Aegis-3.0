def entry_signal(analysis):

    recommendation = analysis["recommendation"]

    indicators = analysis["indicators"]

    rsi = indicators["rsi14"]

    macd = indicators["macd"]

    if macd is None:
        return None

    histogram = macd["histogram"]

    if recommendation in ("BUY", "STRONG BUY"):

        if histogram > 0 and 35 <= rsi <= 65:

            return "LONG"

    if recommendation in ("SELL", "STRONG SELL"):

        if histogram < 0 and 35 <= rsi <= 65:

            return "SHORT"

    return None