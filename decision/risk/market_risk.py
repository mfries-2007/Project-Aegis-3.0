class RiskScore:

    def calculate(self, analysis):

        score = 50

        indicators = analysis["indicators"]

        rsi = indicators["rsi14"]
        adx = indicators["adx14"]
        atr = indicators["atr14"]
        macd = indicators.get("macd")

        if macd is None:
            histogram = 0
        else:
            histogram = macd.get("histogram", 0)
        # Trend strength lowers risk
        if adx > 40:
            score -= 20
        elif adx > 30:
            score -= 12
        elif adx > 25:
            score -= 6

        # Momentum confirmation
        if abs(histogram) > 20:
            score -= 10
        elif abs(histogram) > 10:
            score -= 5

        # RSI extremes increase risk
        if rsi > 80 or rsi < 20:
            score += 18
        elif rsi > 70 or rsi < 30:
            score += 10

        # High ATR increases uncertainty
        if atr > 100:
            score += 15
        elif atr > 60:
            score += 8

        if score < 0:
            score = 0

        if score > 100:
            score = 100

        return round(score)