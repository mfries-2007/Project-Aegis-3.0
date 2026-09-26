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

        # Contract: position is ONE dict or None. The live pipeline
        # used to feed the positions LIST here; an empty list is
        # not-None, which took this branch forever and made the live
        # action verdict EXIT/HOLD/MONITOR-only (no entry was ever
        # reachable). Falsy shapes now read as flat; 2026-09-26.
        if position:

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