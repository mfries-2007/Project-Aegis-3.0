"""
Market Regime Detection
"""


def regime(trend, strength, volatility):

    # -----------------------------
    # Trending Bull
    # -----------------------------

    if (
        trend == "BULLISH"
        and strength in (
            "MODERATE",
            "STRONG",
        )
    ):
        return "TRENDING_BULL"

    # -----------------------------
    # Trending Bear
    # -----------------------------

    if (
        trend == "BEARISH"
        and strength in (
            "MODERATE",
            "STRONG",
        )
    ):
        return "TRENDING_BEAR"

    # -----------------------------
    # Range
    # -----------------------------

    if (
        strength == "WEAK"
        and volatility != "HIGH"
    ):
        return "RANGING"

    # -----------------------------
    # Volatile
    # -----------------------------

    if volatility == "HIGH":
        return "VOLATILE"

    # -----------------------------
    # Default
    # -----------------------------

    return "UNKNOWN"