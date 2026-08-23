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

        # -------------------------------------------------
        # RANGE DATA
        # -------------------------------------------------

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

        reaction = range_data.get(
            "reaction",
            False
        )

        boundary_strength = range_data.get(
            "boundary_strength",
            0
        )

        range_quality = range_data.get(
            "quality",
            "UNKNOWN"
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
        # RANGE POSITION
        #
        # LOW  -> BUY from support
        # HIGH -> SELL from resistance
        # MID  -> NO TRADE
        # -------------------------------------------------

        if position == "LOW":

            side = "BUY"

            reason = "Price near range support"

        elif position == "HIGH":

            side = "SELL"

            reason = "Price near range resistance"

        else:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Price inside range",
            }

        # -------------------------------------------------
        # BASE CONFIDENCE
        # -------------------------------------------------

        confidence = 55

        # -------------------------------------------------
        # BOUNDARY CONFIRMATION
        # -------------------------------------------------

        if confirmed:

            confidence += 15

        else:

            confidence -= 5

        # -------------------------------------------------
        # PRICE REACTION
        #
        # A range entry should preferably show rejection
        # from the boundary.
        # -------------------------------------------------

        if reaction:

            confidence += 12

        # -------------------------------------------------
        # BOUNDARY STRENGTH
        # -------------------------------------------------

        if isinstance(
            boundary_strength,
            (int, float),
        ):

            if boundary_strength >= 80:

                confidence += 10

            elif boundary_strength >= 60:

                confidence += 6

            elif boundary_strength >= 40:

                confidence += 2

            else:

                confidence -= 5

        # -------------------------------------------------
        # RANGE QUALITY
        # -------------------------------------------------

        if range_quality == "HIGH":

            confidence += 8

        elif range_quality == "MEDIUM":

            confidence += 4

        elif range_quality == "LOW":

            confidence -= 8

        # -------------------------------------------------
        # MARKET CONDITIONS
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

        # A strong trend makes range reversals dangerous.

        if strength == "STRONG":

            confidence -= 8

        # -------------------------------------------------
        # BUY RANGE ENTRY
        # -------------------------------------------------

        if side == "BUY":

            if trend == "BULLISH":

                confidence += 4

            elif trend == "BEARISH":

                confidence -= 5

            if momentum in (
                "BULLISH",
                "STRONG_BULLISH",
            ):

                confidence += 5

            elif momentum == "STRONG_BEARISH":

                confidence -= 6

        # -------------------------------------------------
        # SELL RANGE ENTRY
        # -------------------------------------------------

        elif side == "SELL":

            if trend == "BEARISH":

                confidence += 4

            elif trend == "BULLISH":

                confidence -= 5

            if momentum in (
                "BEARISH",
                "STRONG_BEARISH",
            ):

                confidence += 5

            elif momentum == "STRONG_BULLISH":

                confidence -= 6

        # -------------------------------------------------
        # CONFIDENCE LIMIT
        # -------------------------------------------------

        confidence = max(
            0,
            min(
                int(confidence),
                95,
            ),
        )

        # -------------------------------------------------
        # HARD QUALITY GATE
        # -------------------------------------------------

        if confidence < 70:

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": confidence,
                "reason": (
                    f"{reason}, "
                    "but range entry quality is insufficient"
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