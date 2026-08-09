class MarketState:

    def calculate(self, analysis):

        regime = analysis["regime"]
        strength = analysis["strength"]
        volatility = analysis["volatility"]

        if regime == "TRENDING" and strength == "STRONG":
            return "EXPANSION"

        if regime == "RANGING":
            return "CONSOLIDATION"

        if volatility == "HIGH":
            return "VOLATILE"

        return "TRANSITION"