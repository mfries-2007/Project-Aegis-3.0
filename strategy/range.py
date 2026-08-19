from strategy.base_strategy import BaseStrategy


class RangeStrategy(BaseStrategy):

    name = "Range"

    def evaluate(self, analysis):

        regime = analysis.get("regime")

        range_data = analysis.get(
            "range",
            {}
        )

        if not isinstance(range_data, dict):
            range_data = {}

        detected = range_data.get(
            "detected",
            False
        )

        support = range_data.get(
            "support"
        )

        resistance = range_data.get(
            "resistance"
        )

        position = range_data.get(
            "position"
        )

        confirmed = range_data.get(
            "confirmed",
            False
        )

        # -------------------------------------------------
        # RANGE REGIME
        # -------------------------------------------------

        if regime not in (
            "RANGING",
            "RANGE",
        ):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Market not ranging",
            }

        # -------------------------------------------------
        # RANGE DETECTION
        # -------------------------------------------------

        if not detected:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Range structure not detected",
            }

        # -------------------------------------------------
        # RANGE BOUNDARIES
        # -------------------------------------------------

        if (
            support is None
            or resistance is None
        ):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Range boundaries unavailable",
            }

        if resistance <= support:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Invalid range boundaries",
            }

        # -------------------------------------------------
        # PRICE LOCATION
        # -------------------------------------------------

        if position == "LOW":

            side = "BUY"

            reason = (
                "Price near range support"
            )

        elif position == "HIGH":

            side = "SELL"

            reason = (
                "Price near range resistance"
            )

        else:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Price inside range",
            }

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------

        confidence = 60

        # Boundary confirmation is important.
        if confirmed:
            confidence += 15
        else:
            confidence -= 10

        # -------------------------------------------------
        # REACTION QUALITY
        # -------------------------------------------------

        reaction = range_data.get(
            "reaction",
            False
        )

        if reaction:
            confidence += 10

        # -------------------------------------------------
        # RANGE POSITION QUALITY
        # -------------------------------------------------

        boundary_strength = range_data.get(
            "boundary_strength",
            0
        )

        if isinstance(
            boundary_strength,
            (int, float),
        ):

            if boundary_strength >= 80:
                confidence += 10

            elif boundary_strength >= 60:
                confidence += 5

        # -------------------------------------------------
        # AVOID TREND CONFLICT
        # -------------------------------------------------

        trend = analysis.get(
            "trend"
        )

        momentum = analysis.get(
            "momentum"
        )

        strength = analysis.get(
            "strength"
        )

        # A range strategy should NOT blindly fight
        # a strong directional market.

        if strength == "STRONG":

            confidence -= 10

        # Strong trend against the intended range
        # reversal reduces confidence.

        if side == "BUY":

            if trend == "BEARISH":
                confidence -= 5

            if momentum == "STRONG_BEARISH":
                confidence -= 5

        elif side == "SELL":

            if trend == "BULLISH":
                confidence -= 5

            if momentum == "STRONG_BULLISH":
                confidence -= 5

        # -------------------------------------------------
        # RANGE QUALITY
        # -------------------------------------------------

        range_quality = range_data.get(
            "quality",
            "UNKNOWN"
        )

        if range_quality == "HIGH":
            confidence += 5

        elif range_quality == "LOW":
            confidence -= 10

        # -------------------------------------------------
        # FINAL CONFIDENCE
        # -------------------------------------------------

        confidence = max(
            0,
            min(
                int(confidence),
                95,
            ),
        )

        # -------------------------------------------------
        # MINIMUM TRADE QUALITY
        # -------------------------------------------------

        if confidence < 70:

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": confidence,
                "reason": (
                    f"{reason}, "
                    "but confirmation is insufficient"
                ),
            }

        # -------------------------------------------------
        # VALID RANGE TRADE
        # -------------------------------------------------

        return {
            "valid": True,
            "strategy": self.name,
            "side": side,
            "confidence": confidence,
            "reason": (
                f"{reason}, "
                "range reaction confirmed"
            ),
        }