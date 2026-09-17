from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    safe_dict,
    upper,
)


class TrendFollowingStrategy(BaseStrategy):

    name = "Trend Following"

    def evaluate(self, analysis):

        analysis = safe_dict(analysis)

        regime = upper(analysis.get("regime"))

        if regime == "TRENDING_BULL":
            side = "BUY"
        elif regime == "TRENDING_BEAR":
            side = "SELL"
        else:
            return make_result(
                self.name,
                reason="Market not trending",
            )

        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))
        strength = upper(analysis.get("strength"))
        volatility = upper(analysis.get("volatility"))

        score = 0
        reasons = []

        # -------------------------------------------------
        # TREND ALIGNMENT
        # -------------------------------------------------

        expected_trend = (
            "BULLISH"
            if side == "BUY"
            else "BEARISH"
        )

        if trend == expected_trend:
            score += 35
            reasons.append("Trend aligned")
        elif trend and trend != expected_trend:
            return make_result(
                self.name,
                side=side,
                reason="Trend label conflicts with regime",
            )

        # -------------------------------------------------
        # MOMENTUM
        # -------------------------------------------------

        if side == "BUY":
            strong_momentum = "STRONG_BULLISH"
            base_momentum = "BULLISH"
        else:
            strong_momentum = "STRONG_BEARISH"
            base_momentum = "BEARISH"

        if momentum == strong_momentum:
            score += 25
            reasons.append("Strong momentum")
        elif momentum == base_momentum:
            score += 20
            reasons.append("Momentum aligned")
        elif momentum:
            score -= 5

        # -------------------------------------------------
        # TREND STRENGTH
        # -------------------------------------------------

        if strength == "STRONG":
            score += 20
            reasons.append("Strong trend")
        elif strength == "MODERATE":
            score += 15
            reasons.append("Moderate trend")
        elif strength == "WEAK":
            score -= 5

        # -------------------------------------------------
        # STRUCTURAL CONTINUATION
        # -------------------------------------------------

        structure = safe_dict(analysis.get("structure"))

        if structure.get("bos", False):
            score += 10
            reasons.append("BOS confirmed")

        # -------------------------------------------------
        # VOLATILITY
        #
        # High volatility increases slippage and the odds
        # of a false continuation, so it is penalised.
        # -------------------------------------------------

        if volatility == "HIGH":
            score -= 5
            reasons.append("High volatility")

        # -------------------------------------------------
        # LOCATION
        # -------------------------------------------------

        score += self._location_score(
            analysis,
            side,
            reasons,
        )

        confidence = int(clamp(score, 0, 95))

        if confidence < self.MIN_CONFIDENCE:

            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason="Trend confirmation insufficient",
            )

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=", ".join(reasons),
        )

    # ------------------------------------------------------------------
    # LOCATION CONFLUENCE
    # ------------------------------------------------------------------

    def _location_score(self, analysis, side, reasons):

        score = 0

        pd = safe_dict(
            analysis.get("premium_discount")
        )
        zone = upper(pd.get("zone"))

        expected_zone = (
            "DISCOUNT"
            if side == "BUY"
            else "PREMIUM"
        )

        if zone == expected_zone:
            score += 6
            reasons.append("Favourable pricing")

        ob = safe_dict(analysis.get("order_block"))

        if (
            ob.get("valid", False)
            and upper(ob.get("direction")) == side
        ):
            score += 6
            reasons.append("Order block aligned")

        return score