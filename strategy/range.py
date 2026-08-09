from strategy.base_strategy import BaseStrategy


class RangeStrategy(BaseStrategy):

    name = "Range"

    def evaluate(self, analysis):

        ind = analysis["indicators"]

        rsi = ind["rsi14"]

        if analysis["regime"] != "RANGING":

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Market not ranging",
            }

        if rsi <= 30:

            return {
                "valid": True,
                "strategy": self.name,
                "side": "BUY",
                "confidence": 80,
                "reason": "Oversold in range",
            }

        if rsi >= 70:

            return {
                "valid": True,
                "strategy": self.name,
                "side": "SELL",
                "confidence": 80,
                "reason": "Overbought in range",
            }

        return {
            "valid": False,
            "strategy": self.name,
            "side": None,
            "confidence": 0,
            "reason": "No range opportunity",
        }