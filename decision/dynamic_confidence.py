class DynamicConfidence:

    def calculate(

    self,

    analysis,

    strategy,

):

        confidence = 0

        recommendation = analysis["recommendation"]

        strength = analysis["strength"]

        trend = analysis["trend"]

        if recommendation == "STRONG BUY":

            confidence += 35

        elif recommendation == "BUY":

            confidence += 25

        elif recommendation == "SELL":

            confidence += 25

        elif recommendation == "STRONG SELL":

            confidence += 35

        if strength == "STRONG":

            confidence += 30

        elif strength == "MEDIUM":

            confidence += 20

        else:

            confidence += 10

        if trend in ("BULLISH", "BEARISH"):

            confidence += 25

        if strategy["valid"]:

            confidence += 10

        return min(confidence, 100)