class ActionEngine:

    def calculate(
        self,
        strategy,
        confidence,
        probability,
        risk_score,
        position=None,
    ):

        bull = probability["bull"]
        bear = probability["bear"]

        if position is not None:

            if confidence < 40:
                return "EXIT"

            if confidence >= 75:
                return "HOLD"

            return "MONITOR"

        if not strategy["valid"]:
            return "NO TRADE"

        if confidence >= 85 and bull >= 70 and risk_score <= 30:
            return "STRONG BUY"

        if confidence >= 75 and bull >= 60:
            return "BUY"

        if confidence >= 75 and bear >= 60:
            return "SELL"

        if confidence >= 60:
            return "WATCH"

        return "WAIT"