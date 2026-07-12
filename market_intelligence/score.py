"""
Market Score
"""


def score(trend, momentum, strength):

    score = 50

    # Trend

    if trend == "BULLISH":
        score += 20

    elif trend == "BEARISH":
        score -= 20

    # Momentum

    if momentum == "STRONG_BULLISH":
        score += 25

    elif momentum == "BULLISH":
        score += 15

    elif momentum == "BEARISH":
        score -= 15

    elif momentum == "STRONG_BEARISH":
        score -= 25

    # Strength

    if strength == "STRONG":
        score += 10

    elif strength == "MODERATE":
        score += 5

    elif strength == "WEAK":
        score -= 10

    return max(0, min(score, 100))