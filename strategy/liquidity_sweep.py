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

        # -------------------------------------------------
        # DETECTOR DATA
        # -------------------------------------------------

        valid = liquidity.get(
            "valid",
            False
        )

        direction = liquidity.get(
            "direction",
            "NONE"
        )

        buy_side = liquidity.get(
            "buy_side",
            False
        )

        sell_side = liquidity.get(
            "sell_side",
            False
        )

        equal_highs = liquidity.get(
            "equal_highs",
            False
        )

        equal_lows = liquidity.get(
            "equal_lows",
            False
        )

        stop_hunt = liquidity.get(
            "stop_hunt",
            False
        )

        score = liquidity.get(
            "score",
            0
        )

        # -------------------------------------------------
        # NO VALID SWEEP
        # -------------------------------------------------

        if not valid:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "No liquidity sweep detected",
            }

        # -------------------------------------------------
        # DIRECTION
        #
        # Buy-side liquidity swept:
        #     possible bearish reversal -> SELL
        #
        # Sell-side liquidity swept:
        #     possible bullish reversal -> BUY
        # -------------------------------------------------

        if direction in (
            "BUY",
            "SELL",
        ):

            side = direction

        elif sell_side and not buy_side:

            side = "BUY"

        elif buy_side and not sell_side:

            side = "SELL"

        else:

            return {
                "valid": False,
                "strategy": self.name,
                "side": None,
                "confidence": 0,
                "reason": "Liquidity sweep direction unclear",
            }

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------

        confidence = 55

        # Equal liquidity level confirmed
        if equal_highs or equal_lows:

            confidence += 10

        # Detector identified a stop hunt
        if stop_hunt:

            confidence += 10

        # Detector score
        if score >= 15:

            confidence += 10

        elif score >= 10:

            confidence += 7

        elif score >= 5:

            confidence += 4

        # -------------------------------------------------
        # QUALITY
        # -------------------------------------------------

        if (
            buy_side
            and equal_highs
        ):

            quality = "STRONG"

        elif (
            sell_side
            and equal_lows
        ):

            quality = "STRONG"

        elif equal_highs or equal_lows:

            quality = "MODERATE"

        else:

            quality = "WEAK"

        # -------------------------------------------------
        # QUALITY GATE
        #
        # A sweep without a meaningful liquidity pool
        # should not become a standalone trade.
        # -------------------------------------------------

        if quality == "WEAK":

            return {
                "valid": False,
                "strategy": self.name,
                "side": side,
                "confidence": confidence,
                "reason": "Liquidity sweep quality too weak",
            }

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
                "reason": (
                    "Liquidity sweep confirmation "
                    "too weak"
                ),
            }

        # -------------------------------------------------
        # VALID SWEEP
        # -------------------------------------------------

        return {
            "valid": True,
            "strategy": self.name,
            "side": side,
            "confidence": confidence,
            "reason": (
                f"{side} liquidity sweep "
                f"confirmed ({quality})"
            ),
        }