def build_reasons(analysis, side):

    reasons = []

    trend = analysis["trend"]
    momentum = analysis["momentum"]
    strength = analysis["strength"]

    indicators = analysis["indicators"]

    rsi = indicators["rsi14"]
    macd = indicators["macd"]

    # Trend

    if trend == "BULLISH":
        reasons.append("EMA20 is above EMA50 (Bullish trend)")

    elif trend == "BEARISH":
        reasons.append("EMA20 is below EMA50 (Bearish trend)")

    # Momentum

    if momentum == "STRONG_BULLISH":
        reasons.append("Strong bullish momentum detected")

    elif momentum == "BULLISH":
        reasons.append("Bullish momentum detected")

    elif momentum == "STRONG_BEARISH":
        reasons.append("Strong bearish momentum detected")

    elif momentum == "BEARISH":
        reasons.append("Bearish momentum detected")

    # Strength

    if strength == "STRONG":
        reasons.append("ADX confirms a strong trend")

    elif strength == "MODERATE":
        reasons.append("Trend strength is moderate")

    else:
        reasons.append("Weak trend strength")

    # MACD

    if macd:

        if macd["histogram"] > 0:
            reasons.append("MACD histogram is positive")

        elif macd["histogram"] < 0:
            reasons.append("MACD histogram is negative")

    # RSI

    if rsi is not None:

        if 30 <= rsi <= 70:
            reasons.append("RSI is in a healthy trading zone")

        elif rsi > 70:
            reasons.append("RSI indicates overbought conditions")

        elif rsi < 30:
            reasons.append("RSI indicates oversold conditions")

    # Final

    if side is None:
        reasons.append("Setup quality below trading threshold")

    return reasons