from strategy.base_strategy import BaseStrategy


class FVGStrategy(BaseStrategy):

    name = "FVG"

    def evaluate(self, analysis):

        fvg = analysis.get(
            "fvg",
            {}
        )

        if not isinstance(fvg, dict):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "FVG data unavailable",
            }

        # -------------------------------------------------
        # DETECTION
        # -------------------------------------------------

        valid = fvg.get(
            "valid",
            False
        )

        if not valid:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": fvg.get(
                    "reason",
                    "No FVG detected",
                ),
            }

        # -------------------------------------------------
        # DIRECTION
        # -------------------------------------------------

        side = fvg.get(
            "direction"
        )

        if side not in (
            "BUY",
            "SELL",
        ):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "FVG direction unclear",
            }

        regime = analysis.get("regime")
        if (
            (regime == "TRENDING_BULL" and side == "SELL")
            or (regime == "TRENDING_BEAR" and side == "BUY")
        ):
            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": 0,
                "reason": "FVG conflicts with directional regime",
            }

        # -------------------------------------------------
        # MITIGATION
        # -------------------------------------------------

        filled = fvg.get(
            "filled",
            False
        )

        if filled:

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": 0,
                "reason": "FVG already mitigated",
            }

        # -------------------------------------------------
        # QUALITY
        # -------------------------------------------------

        quality = fvg.get(
            "quality",
            "LOW"
        )

        score = fvg.get(
            "score",
            0
        )

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------

        confidence = 60

        if quality == "VERY_HIGH":
            confidence += 25

        elif quality == "HIGH":
            confidence += 20

        elif quality == "GOOD":
            confidence += 12

        elif quality == "AVERAGE":
            confidence += 5

        elif quality == "LOW":
            confidence -= 10

        # Detector score contributes modestly.
        confidence += min(
            int(score),
            10,
        )

        confidence = min(
            confidence,
            95,
        )

        # -------------------------------------------------
        # MINIMUM QUALITY
        # -------------------------------------------------

        if quality == "LOW":

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": confidence,
                "reason": "FVG quality too weak",
            }

        if confidence < 70:

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": confidence,
                "reason": "FVG confirmation too weak",
            }

        # -------------------------------------------------
        # VALID FVG
        # -------------------------------------------------

        return {
            "valid": True,
            "strategy": self.name,
            "side": side,
            "confidence": confidence,
            "reason": (
                f"{side} FVG confirmed "
                f"({quality})"
            ),
        }