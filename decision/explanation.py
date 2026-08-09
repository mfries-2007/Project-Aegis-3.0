def explanation(analysis, strategy):

    text = []

    text.append(
        f"Strategy Selected: {strategy['strategy']}."
    )

    if analysis["trend"] == "BULLISH":
        text.append(
            "Market trend is bullish."
        )

    elif analysis["trend"] == "BEARISH":
        text.append(
            "Market trend is bearish."
        )

    if analysis["momentum"] == "STRONG_BULLISH":
        text.append(
            "Strong bullish momentum detected."
        )

    elif analysis["momentum"] == "STRONG_BEARISH":
        text.append(
            "Strong bearish momentum detected."
        )

    elif analysis["momentum"] == "BULLISH":
        text.append(
            "Bullish momentum supports the trend."
        )

    elif analysis["momentum"] == "BEARISH":
        text.append(
            "Bearish momentum supports the trend."
        )

    if analysis["strength"] == "STRONG":
        text.append(
            "ADX confirms a strong trend."
        )

    elif analysis["strength"] == "MODERATE":
        text.append(
            "Trend strength is moderate."
        )

    if analysis["volatility"] == "HIGH":
        text.append(
            "Market volatility is elevated."
        )

    text.append(strategy["reason"])

    return text