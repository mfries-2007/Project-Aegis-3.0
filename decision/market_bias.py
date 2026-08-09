class MarketBias:

    def calculate(self, analysis):

        bull = 0
        bear = 0

        if analysis["trend"] == "BULLISH":
            bull += 35
        elif analysis["trend"] == "BEARISH":
            bear += 35

        if analysis["momentum"] in ("BULLISH", "STRONG_BULLISH"):
            bull += 25
        elif analysis["momentum"] in ("BEARISH", "STRONG_BEARISH"):
            bear += 25

        if analysis["strength"] == "STRONG":
            bull += 15
            bear += 15
        elif analysis["strength"] == "MODERATE":
            bull += 8
            bear += 8

        if analysis["recommendation"] in ("BUY", "STRONG BUY"):
            bull += 25
        elif analysis["recommendation"] in ("SELL", "STRONG SELL"):
            bear += 25

        total = bull + bear

        if total == 0:
            return {
                "bullish": 50,
                "bearish": 50,
                "bias": "NEUTRAL",
            }

        bull = round(bull / total * 100)
        bear = 100 - bull

        if bull >= 60:
            bias = "BULLISH"
        elif bear >= 60:
            bias = "BEARISH"
        else:
            bias = "NEUTRAL"

        return {
            "bullish": bull,
            "bearish": bear,
            "bias": bias,
        }