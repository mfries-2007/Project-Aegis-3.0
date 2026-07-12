"""
Market Recommendation
"""


def recommendation(trend, momentum, strength):

    score = 0

    # Trend

    if trend == "BULLISH":
        score += 2

    elif trend == "BEARISH":
        score -= 2

    # Momentum

    if momentum == "STRONG_BULLISH":
        score += 2

    elif momentum == "BULLISH":
        score += 1

    elif momentum == "BEARISH":
        score -= 1

    elif momentum == "STRONG_BEARISH":
        score -= 2

    # Strength

    if strength == "STRONG":
        score += 1

    elif strength == "WEAK":
        score -= 1

    # Final Decision

    if score >= 4:
        return "STRONG BUY"

    if score >= 2:
        return "BUY"

    if score <= -4:
        return "STRONG SELL"

    if score <= -2:
        return "SELL"

    return "WAIT"