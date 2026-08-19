from strategy.base_strategy import BaseStrategy


class BreakoutStrategy(BaseStrategy):

    name = "Breakout"

    def evaluate(self, analysis):

        regime = analysis.get("regime")
        trend = analysis.get("trend")
        momentum = analysis.get("momentum")
        strength = analysis.get("strength")

        breakout = analysis.get("breakout")

        if not breakout:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "No breakout detected",
            }

        if not breakout.get("confirmed", False):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Breakout not confirmed",
            }

        direction = breakout.get("direction")

        if direction not in (
            "BULLISH",
            "BEARISH",
        ):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Invalid breakout direction",
            }

        score = 0
        reasons = []

        # --------------------------------------------------
        # BREAKOUT DIRECTION
        # --------------------------------------------------

        score += 40

        reasons.append(
            "Confirmed breakout"
        )

        # --------------------------------------------------
        # TREND ALIGNMENT
        # --------------------------------------------------

        if direction == "BULLISH":

            if trend == "BULLISH":

                score += 20

                reasons.append(
                    "Trend aligned bullish"
                )

            elif trend == "BEARISH":

                score -= 20

                reasons.append(
                    "Trend conflicts with breakout"
                )

        elif direction == "BEARISH":

            if trend == "BEARISH":

                score += 20

                reasons.append(
                    "Trend aligned bearish"
                )

            elif trend == "BULLISH":

                score -= 20

                reasons.append(
                    "Trend conflicts with breakout"
                )

        # --------------------------------------------------
        # MOMENTUM
        # --------------------------------------------------

        if direction == "BULLISH":

            if momentum in (
                "BULLISH",
                "STRONG_BULLISH",
                "STRONG",
            ):

                score += 15

                reasons.append(
                    "Bullish momentum confirmed"
                )

        elif direction == "BEARISH":

            if momentum in (
                "BEARISH",
                "STRONG_BEARISH",
                "STRONG",
            ):

                score += 15

                reasons.append(
                    "Bearish momentum confirmed"
                )

        # --------------------------------------------------
        # MARKET STRENGTH
        # --------------------------------------------------

        if strength == "STRONG":

            score += 15

            reasons.append(
                "Strong market strength"
            )

        elif strength == "MODERATE":

            score += 8

            reasons.append(
                "Moderate market strength"
            )

        # --------------------------------------------------
        # MINIMUM QUALITY
        # --------------------------------------------------

        if score < 60:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": max(score, 0),
                "reason": "Breakout quality insufficient",
            }

        # --------------------------------------------------
        # LONG BREAKOUT
        # --------------------------------------------------

        if direction == "BULLISH":

            return {
                "valid": True,
                "strategy": self.name,
                "side": "BUY",
                "confidence": min(score, 95),
                "reason": "; ".join(reasons),
            }

        # --------------------------------------------------
        # SHORT BREAKOUT
        # --------------------------------------------------

        if direction == "BEARISH":

            return {
                "valid": True,
                "strategy": self.name,
                "side": "SELL",
                "confidence": min(score, 95),
                "reason": "; ".join(reasons),
            }

        return {
            "valid": False,
            "strategy": self.name,
            "side": None,
            "confidence": 0,
            "reason": "Breakout rejected",
        }