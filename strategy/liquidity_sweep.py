from strategy.base_strategy import BaseStrategy


class LiquiditySweepStrategy(BaseStrategy):

    name = "Liquidity Sweep"

    def evaluate(self, analysis):

        liquidity = analysis.get(
            "liquidity_sweep",
            {}
        )

        if not isinstance(liquidity, dict):

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Liquidity sweep data unavailable",
            }

        detected = liquidity.get(
            "detected",
            False
        )

        side = liquidity.get(
            "side"
        )

        confirmed = liquidity.get(
            "confirmed",
            False
        )

        strength = liquidity.get(
            "strength",
            "WEAK"
        )

        if not detected:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "No liquidity sweep detected",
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
                "reason": "Liquidity sweep direction unclear",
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
                "reason": "Liquidity sweep confirmation too weak",
            }

        return {
            "valid": True,
            "strategy": self.name,
            "side": side,
            "confidence": confidence,
            "reason": "Liquidity sweep confirmed",
        }