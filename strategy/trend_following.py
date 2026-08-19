from strategy.base_strategy import BaseStrategy


class TrendFollowingStrategy(BaseStrategy):

    name = "Trend Following"

    def evaluate(self, analysis):

        regime = analysis.get("regime")
        trend = analysis.get("trend")
        momentum = analysis.get("momentum")
        strength = analysis.get("strength")

        # -------------------------------------------------
        # MARKET REGIME CHECK
        # -------------------------------------------------

        if regime not in (
            "TRENDING_BULL",
            "TRENDING_BEAR",
        ):
            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Market not trending",
            }

        # -------------------------------------------------
        # BULLISH TREND
        # -------------------------------------------------

        if regime == "TRENDING_BULL":

            score = 0
            reasons = []

            if trend == "BULLISH":
                score += 40
                reasons.append("Bull trend")

            if momentum in (
                "BULLISH",
                "STRONG_BULLISH",
            ):
                score += 30
                reasons.append("Bull momentum")

            if strength in (
                "MODERATE",
                "STRONG",
            ):
                score += 30
                reasons.append("Trend strength confirmed")

            if score >= 70:

                return {
                    "valid": True,
                    "strategy": self.name,
                    "side": "BUY",
                    "confidence": score,
                    "reason": ", ".join(reasons),
                }

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": score,
                "reason": "Bull trend confirmation insufficient",
            }

        # -------------------------------------------------
        # BEARISH TREND
        # -------------------------------------------------

        if regime == "TRENDING_BEAR":

            score = 0
            reasons = []

            if trend == "BEARISH":
                score += 40
                reasons.append("Bear trend")

            if momentum in (
                "BEARISH",
                "STRONG_BEARISH",
            ):
                score += 30
                reasons.append("Bear momentum")

            if strength in (
                "MODERATE",
                "STRONG",
            ):
                score += 30
                reasons.append("Trend strength confirmed")

            if score >= 70:

                return {
                    "valid": True,
                    "strategy": self.name,
                    "side": "SELL",
                    "confidence": score,
                    "reason": ", ".join(reasons),
                }

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": score,
                "reason": "Bear trend confirmation insufficient",
            }

        # -------------------------------------------------
        # FALLBACK
        # -------------------------------------------------

        return {
            "valid": False,
            "strategy": self.name,
            "side": None,
            "confidence": 0,
            "reason": "Trend confirmation missing",
        }