from strategy.base_strategy import BaseStrategy


class BreakoutStrategy(BaseStrategy):

    name = "Breakout"

    def evaluate(self, analysis):

        trend = analysis.get(
            "trend"
        )

        momentum = analysis.get(
            "momentum"
        )

        strength = analysis.get(
            "strength"
        )

        regime = analysis.get(
            "regime"
        )

        breakout = analysis.get(
            "breakout",
            {}
        )

        volume = analysis.get(
            "volume",
            {}
        )

        if not isinstance(breakout, dict):

            breakout = {}

        if not isinstance(volume, dict):

            volume = {}

        # -------------------------------------------------
        # BREAKOUT DATA
        # -------------------------------------------------

        detected = breakout.get(
            "detected",
            False
        )

        direction = breakout.get(
            "side",
            breakout.get(
                "direction"
            )
        )

        confirmed = breakout.get(
            "confirmed",
            False
        )

        strength_score = breakout.get(
            "strength",
            0
        )

        retest = breakout.get(
            "retest",
            False
        )

        rejection = breakout.get(
            "rejection",
            False
        )

        level = breakout.get(
            "level"
        )

        breakout_price = breakout.get(
            "price"
        )

        # -------------------------------------------------
        # BASIC VALIDATION
        # -------------------------------------------------

        if not detected:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "No breakout detected",
            }

        if direction not in (
            "BUY",
            "SELL",
        ):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Breakout direction unclear",
            }

        # A breakout against a confirmed directional regime is more likely
        # to be a liquidity trap than a continuation setup.
        if (
            regime == "TRENDING_BULL"
            and direction == "SELL"
        ) or (
            regime == "TRENDING_BEAR"
            and direction == "BUY"
        ):
            return {
                "valid": False,
                "strategy": self.name,
                "side": direction,
                "confidence": 0,
                "reason": "Breakout conflicts with directional regime",
            }

        # -------------------------------------------------
        # BASE CONFIDENCE
        # -------------------------------------------------

        confidence = 55

        # -------------------------------------------------
        # BREAKOUT CONFIRMATION
        # -------------------------------------------------

        if confirmed:

            confidence += 15

        else:

            confidence -= 5

        # -------------------------------------------------
        # BREAKOUT STRENGTH
        #
        # Supports either numeric strength or labels.
        # -------------------------------------------------

        if isinstance(
            strength_score,
            (int, float),
        ):

            if strength_score >= 80:

                confidence += 12

            elif strength_score >= 60:

                confidence += 8

            elif strength_score >= 40:

                confidence += 4

            elif strength_score > 0:

                confidence -= 3

        elif isinstance(
            strength_score,
            str,
        ):

            strength_name = strength_score.upper()

            if strength_name == "STRONG":

                confidence += 12

            elif strength_name == "MODERATE":

                confidence += 7

            elif strength_name == "WEAK":

                confidence -= 5

        # -------------------------------------------------
        # VOLUME
        # -------------------------------------------------

        volume_confirmed = volume.get(
            "confirmed",
            False
        )

        if volume_confirmed:

            confidence += 10

        # Volume is confirmation, not an absolute requirement.
        # This prevents legitimate breakouts from being
        # permanently rejected just because volume data is weak.

        # -------------------------------------------------
        # RETEST
        #
        # A successful retest is stronger than a raw breakout.
        # -------------------------------------------------

        if retest:

            confidence += 8

        # -------------------------------------------------
        # REJECTION
        #
        # Rejection can confirm that the broken level is
        # holding as new support/resistance.
        # -------------------------------------------------

        if rejection:

            confidence += 5

        # -------------------------------------------------
        # TREND ALIGNMENT
        # -------------------------------------------------

        if direction == "BUY":

            if trend == "BULLISH":

                confidence += 8

            elif trend == "BEARISH":

                confidence -= 5

        elif direction == "SELL":

            if trend == "BEARISH":

                confidence += 8

            elif trend == "BULLISH":

                confidence -= 5

        # -------------------------------------------------
        # MOMENTUM ALIGNMENT
        # -------------------------------------------------

        if direction == "BUY":

            if momentum in (
                "BULLISH",
                "STRONG_BULLISH",
            ):

                confidence += 7

            elif momentum == "STRONG_BEARISH":

                confidence -= 7

        elif direction == "SELL":

            if momentum in (
                "BEARISH",
                "STRONG_BEARISH",
            ):

                confidence += 7

            elif momentum == "STRONG_BULLISH":

                confidence -= 7

        # -------------------------------------------------
        # MARKET STRENGTH
        # -------------------------------------------------

        if strength == "STRONG":

            confidence += 5

        elif strength == "MODERATE":

            confidence += 3

        # -------------------------------------------------
        # RANGE BREAKOUT
        #
        # Breakouts from ranges are valid, but we want
        # stronger confirmation before accepting them.
        # -------------------------------------------------

        if regime in (
            "RANGING",
            "RANGE",
        ):

            if not volume_confirmed and not retest:

                confidence -= 8

        # -------------------------------------------------
        # LEVEL VALIDATION
        #
        # If the detector provides both a level and the
        # breakout price, verify that price actually crossed
        # the level in the expected direction.
        # -------------------------------------------------

        if (
            isinstance(level, (int, float))
            and isinstance(
                breakout_price,
                (int, float),
            )
        ):

            if direction == "BUY":

                if breakout_price <= level:

                    return {
                        "valid": False,
                        "strategy": self.name,
                        "side": direction,
                        "confidence": 0,
                        "reason": (
                            "BUY breakout did not "
                            "close above breakout level"
                        ),
                    }

            elif direction == "SELL":

                if breakout_price >= level:

                    return {
                        "valid": False,
                        "strategy": self.name,
                        "side": direction,
                        "confidence": 0,
                        "reason": (
                            "SELL breakout did not "
                            "close below breakout level"
                        ),
                    }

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
        # MINIMUM QUALITY
        # -------------------------------------------------

        if confidence < 70:

            return {
                "valid": False,
                "strategy": self.name,
                "side": direction,
                "confidence": confidence,
                "reason": (
                    "Breakout confirmation "
                    "too weak"
                ),
            }

        # -------------------------------------------------
        # FINAL BREAKOUT
        # -------------------------------------------------

        reasons = [
            "Breakout confirmed"
        ]

        if volume_confirmed:

            reasons.append(
                "Volume confirmed"
            )

        if retest:

            reasons.append(
                "Successful retest"
            )

        if rejection:

            reasons.append(
                "Level rejection confirmed"
            )

        if direction == "BUY":

            if trend == "BULLISH":

                reasons.append(
                    "Bull trend aligned"
                )

            if momentum in (
                "BULLISH",
                "STRONG_BULLISH",
            ):

                reasons.append(
                    "Bull momentum aligned"
                )

        elif direction == "SELL":

            if trend == "BEARISH":

                reasons.append(
                    "Bear trend aligned"
                )

            if momentum in (
                "BEARISH",
                "STRONG_BEARISH",
            ):

                reasons.append(
                    "Bear momentum aligned"
                )

        return {
            "valid": True,
            "strategy": self.name,
            "side": direction,
            "confidence": confidence,
            "reason": ", ".join(reasons),
        }