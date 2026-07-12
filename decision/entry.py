def entry_signal(analysis):

    recommendation = analysis["recommendation"]
    trend = analysis["trend"]
    momentum = analysis["momentum"]
    strength = analysis["strength"]
    score = analysis["score"]

    indicators = analysis["indicators"]

    rsi = indicators["rsi14"]
    macd = indicators["macd"]

    if rsi is None or macd is None:
        return None

    histogram = macd["histogram"]

    # ---------------- LONG ---------------- #

    if recommendation in ("BUY", "STRONG BUY"):

        if (
            histogram > 0
            and trend == "BULLISH"
            and momentum in ("BULLISH", "STRONG_BULLISH")
            and strength == "STRONG"
            and score >= 50
            and rsi < 80
        ):
            return "LONG"

    # ---------------- SHORT ---------------- #

    if recommendation in ("SELL", "STRONG SELL"):

        if (
            histogram < 0
            and trend == "BEARISH"
            and momentum in ("BEARISH", "STRONG_BEARISH")
            and strength == "STRONG"
            and score >= 50
            and rsi > 20
        ):
            return "SHORT"

    return None