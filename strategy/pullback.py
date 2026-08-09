from strategy.base_strategy import BaseStrategy


class PullbackStrategy(BaseStrategy):

    name = "Pullback"

    def evaluate(self, analysis):

        regime = analysis["regime"]
        trend = analysis["trend"]

        ind = analysis["indicators"]
        rsi = ind["rsi14"]
        ema20 = ind["ema20"]
        ema50 = ind["ema50"]

        if regime != "TRENDING_BULL":
            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Not a bullish trend",
            }

        if (
            trend == "BULLISH"
            and 40 <= rsi <= 55
            and ema20 > ema50
        ):
            return {
                "valid": True,
                "strategy": self.name,
                "side": "BUY",
                "confidence": 82,
                "reason": "Healthy pullback in uptrend",
            }

        return {
            "valid": False,
            "strategy": self.name,
            "side": None,
            "confidence": 0,
            "reason": "No pullback setup",
        }