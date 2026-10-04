from strategy.base_strategy import BaseStrategy
from strategy.confidence_score import ConfidenceScore
from strategy.helpers import (
    make_result,
    num,
    resolve_price,
    safe_dict,
    side_from_labels,
    upper,
)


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

        side = side_from_labels(
            direction,
            buy_side=buy_side,
            sell_side=sell_side,
        )

        if side is None:

            return make_result(
                self.name,
                reason="Liquidity sweep direction unclear",
            )

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------

        score = ConfidenceScore(55, "sweep_detected")

        # Equal liquidity level confirmed
        if equal_highs or equal_lows:

            score.add(10, "equal_levels")
        if stop_hunt:

            score.add(10, "stop_hunt")
        if score >= 15:

            score.add(10, "detector_score_15")
        elif score >= 10:

            score.add(7, "detector_score_10")
        elif score >= 5:

            score.add(4, "detector_score_5")
        # PRICING LOCATION
        #
        # A sweep that reclaims into discount (BUY) or
        # premium (SELL) is a genuine reversal, not noise.
        # -------------------------------------------------

        pd = analysis.get(
            "premium_discount",
            {}
        )

        if isinstance(pd, dict):

            zone = str(
                pd.get("zone", "")
            ).upper()

            expected_zone = (
                "DISCOUNT"
                if side == "BUY"
                else "PREMIUM"
            )

            if zone == expected_zone:

                score.add(8, "zone_reclaim")
        # STRUCTURAL CONFLUENCE
        # -------------------------------------------------

        structure = analysis.get(
            "structure",
            {}
        )

        if (
            isinstance(structure, dict)
            and structure.get("bos", False)
        ):

            score.add(5, "bos_confirmed")
        ob = analysis.get(
            "order_block",
            {}
        )

        if (
            isinstance(ob, dict)
            and ob.get("valid", False)
            and str(
                ob.get("direction", "")
            ).upper() == side
        ):

            score.add(5, "order_block_aligned")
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

            return make_result(
                self.name,
                side=side,
                confidence=score.total,
                reason="Liquidity sweep quality too weak",
            )

        confidence = min(
            score.total,
            95,
        )

        if score.total < self.MIN_CONFIDENCE:

            return make_result(
                self.name,
                side=side,
                confidence=score.total,
                reason="Liquidity sweep confirmation too weak",
            )

        # -------------------------------------------------
        # STRUCTURAL STOP / TARGET
        # -------------------------------------------------

        structural_sl, structural_tp = self._structural_levels(
            analysis,
            side,
            liquidity,
        )

        # -------------------------------------------------
        # VALID SWEEP
        # -------------------------------------------------

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=score.total,
            reason=f"{side} liquidity sweep confirmed ({quality})",
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            invalidation_level=structural_sl,
            **score.as_extra(),
        )

    # ------------------------------------------------------------------
    # STRUCTURAL LEVELS
    # ------------------------------------------------------------------

    def _structural_levels(self, analysis, side, liquidity):

        price = resolve_price(analysis)

        atr = num(
            safe_dict(analysis.get("indicators")).get("atr14")
        )

        wick = None

        for key in (
            "wick",
            "extreme",
            "sweep_low",
            "sweep_high",
            "low",
            "high",
        ):
            candidate = num(liquidity.get(key))
            if candidate is not None:
                wick = candidate
                break

        if wick is None:
            return None, None

        if atr is not None and atr > 0:
            buffer = atr * 0.25
        else:
            buffer = abs(wick) * 0.001

        if side == "BUY":
            structural_sl = wick - buffer
        else:
            structural_sl = wick + buffer

        structural_tp = None

        range_data = safe_dict(analysis.get("range"))

        support = num(range_data.get("support"))
        resistance = num(range_data.get("resistance"))

        equilibrium = None

        if support is not None and resistance is not None:
            equilibrium = (support + resistance) / 2.0

        if equilibrium is not None:
            structural_tp = equilibrium
        elif price is not None:
            risk = abs(price - structural_sl)
            if risk > 0:
                if side == "BUY":
                    structural_tp = price + (risk * 2)
                else:
                    structural_tp = price - (risk * 2)

        return structural_sl, structural_tp