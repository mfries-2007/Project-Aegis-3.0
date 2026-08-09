from strategy.base_strategy import BaseStrategy


class TrendFollowingStrategy(BaseStrategy):

    name = "Trend Following"

    def evaluate(self, analysis):

        if analysis["regime"] not in (
            "TRENDING_BULL",
            "TRENDING_BEAR",
        ):
            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Market not trending",
            }

        trend = analysis["trend"]
        momentum = analysis["momentum"]
        strength = analysis["strength"]

        if (
            trend == "BULLISH"
            and momentum in (
                "BULLISH",
                "STRONG_BULLISH",
            )
            and strength in (
                "MODERATE",
                "STRONG",
            )
        ):

            return {
                "valid": True,
                "strategy": self.name,
                "side": "BUY",
                "confidence": 88,
                "reason": "Bull trend confirmed",
            }

        if (
            trend == "BEARISH"
            and momentum in (
                "BEARISH",
                "STRONG_BEARISH",
            )
            and strength in (
                "MODERATE",
                "STRONG",
            )
        ):

            return {
                "valid": True,
                "strategy": self.name,
                "side": "SELL",
                "confidence": 88,
                "reason": "Bear trend confirmed",
            }

        return {
            "valid": False,
            "strategy": self.name,
            "side": None,
            "confidence": 0,
            "reason": "Trend confirmation missing",
        }