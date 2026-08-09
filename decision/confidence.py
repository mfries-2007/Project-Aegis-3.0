def confidence(analysis):

    score = 50

    if analysis["trend"] == "BULLISH":
        score += 10
    elif analysis["trend"] == "BEARISH":
        score += 10

    if analysis["momentum"] == "STRONG_BULLISH":
        score += 15
    elif analysis["momentum"] == "STRONG_BEARISH":
        score += 15
    elif analysis["momentum"] in ("BULLISH", "BEARISH"):
        score += 8

    if analysis["strength"] == "STRONG":
        score += 15
    elif analysis["strength"] == "MODERATE":
        score += 8

    if analysis["volatility"] == "LOW":
        score += 5

    if analysis["regime"] in (
        "TRENDING_BULL",
        "TRENDING_BEAR",
    ):
        score += 5

    return min(score, 100)