def confidence(analysis):

    score = 0

    recommendation = analysis["recommendation"]
    trend = analysis["trend"]
    momentum = analysis["momentum"]
    strength = analysis["strength"]
    volatility = analysis["volatility"]

    indicators = analysis["indicators"]

    rsi = indicators["rsi14"]
    macd = indicators["macd"]

    # Recommendation

    if recommendation == "STRONG BUY":
        score += 25

    elif recommendation == "BUY":
        score += 20

    elif recommendation == "STRONG SELL":
        score += 25

    elif recommendation == "SELL":
        score += 20

    # Trend

    if trend in ("BULLISH", "BEARISH"):
        score += 15

    # Momentum

    if momentum in (
        "STRONG BULLISH",
        "STRONG BEARISH",
    ):
        score += 20

    elif momentum in (
        "BULLISH",
        "BEARISH",
    ):
        score += 10

    # ADX Strength

    if strength == "STRONG":
        score += 15

    elif strength == "MODERATE":
        score += 8

    # MACD

    if macd is not None:

        if abs(macd["histogram"]) > 0:
            score += 10

    # RSI

    if rsi is not None:

        if 30 <= rsi <= 70:
            score += 10

        elif 20 <= rsi <= 80:
            score += 5

    # Volatility

    if volatility == "LOW":
        score += 5

    elif volatility == "HIGH":
        score -= 5

    score = max(0, min(score, 100))

    return score