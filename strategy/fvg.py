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

        detected = fvg.get(
            "detected",
            False
        )

        side = fvg.get(
            "side"
        )

        confirmed = fvg.get(
            "confirmed",
            False
        )

        mitigated = fvg.get(
            "mitigated",
            False
        )

        strength = fvg.get(
            "strength",
            "WEAK"
        )

        if not detected:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "No FVG detected",
            }

        if mitigated:

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": 0,
                "reason": "FVG already mitigated",
            }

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

        confidence = 60

        if confirmed:
            confidence += 15

        if strength == "STRONG":
            confidence += 15

        elif strength == "MODERATE":
            confidence += 8

        confidence = min(
            confidence,
            95,
        )

        if confidence < 70:

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": confidence,
                "reason": "FVG confirmation too weak",
            }

        return {
            "valid": True,
            "strategy": self.name,
            "side": side,
            "confidence": confidence,
            "reason": "FVG confirmed",
        }