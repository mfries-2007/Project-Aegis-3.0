from strategy.base_strategy import BaseStrategy


class BreakoutStrategy(BaseStrategy):

    name = "Breakout"

    def evaluate(self, analysis):

        ind = analysis["indicators"]

        rsi = ind["rsi14"]
        macd = ind["macd"]
        adx = ind["adx14"]

        if (
            analysis["regime"] == "TRENDING_BULL"
            and rsi > 65
            and macd["histogram"] > 0
            and adx > 25
        ):

            return {
                "valid": True,
                "strategy": self.name,
                "side": "BUY",
                "confidence": 90,
                "reason": "Bullish breakout confirmed",
            }

        if (
            analysis["regime"] == "TRENDING_BEAR"
            and rsi < 35
            and macd["histogram"] < 0
            and adx > 25
        ):

            return {
                "valid": True,
                "strategy": self.name,
                "side": "SELL",
                "confidence": 90,
                "reason": "Bearish breakout confirmed",
            }

        return {
            "valid": False,
            "strategy": self.name,
            "side": None,
            "confidence": 0,
            "reason": "No breakout detected",
        }