from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    make_result,
    num,
    regime_conflicts,
    resolve_price,
    safe_dict,
    upper,
)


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

        side = upper(
            fvg.get("direction")
        )

        if side not in (
            "BUY",
            "SELL",
        ):

            return make_result(
                self.name,
                reason="FVG direction unclear",
            )

        if regime_conflicts(
            analysis.get("regime"),
            side,
        ):

            return make_result(
                self.name,
                side=side,
                reason="FVG conflicts with directional regime",
            )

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

        # -------------------------------------------------
        # PRICING LOCATION
        #
        # A BUY FVG entered from discount, or a SELL FVG
        # entered from premium, has far better expectancy.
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

                confidence += 8

            elif zone in (
                "PREMIUM",
                "DISCOUNT",
            ):

                confidence -= 5

        # -------------------------------------------------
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

            confidence += 5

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

            confidence += 6

        sweep = analysis.get(
            "liquidity_sweep",
            {}
        )

        if (
            isinstance(sweep, dict)
            and sweep.get("valid", False)
            and str(
                sweep.get("direction", "")
            ).upper() == side
        ):

            confidence += 5

        confidence = min(
            confidence,
            95,
        )

        # -------------------------------------------------
        # MINIMUM QUALITY
        # -------------------------------------------------

        if quality == "LOW":

            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason="FVG quality too weak",
            )

        if confidence < self.MIN_CONFIDENCE:

            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason="FVG confirmation too weak",
            )

        # -------------------------------------------------
        # STRUCTURAL STOP / TARGET
        # -------------------------------------------------

        structural_sl, structural_tp = self._structural_levels(
            analysis,
            side,
            fvg,
        )

        # -------------------------------------------------
        # VALID FVG
        # -------------------------------------------------

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=f"{side} FVG confirmed ({quality})",
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            invalidation_level=structural_sl,
        )

    # ------------------------------------------------------------------
    # STRUCTURAL LEVELS
    # ------------------------------------------------------------------

    def _structural_levels(self, analysis, side, fvg):

        lower = num(fvg.get("lower"))
        upper_edge = num(fvg.get("upper"))

        if lower is None or upper_edge is None:
            return None, None

        price = resolve_price(analysis)

        atr = num(
            safe_dict(analysis.get("indicators")).get("atr14")
        )

        if atr is not None and atr > 0:
            buffer = atr * 0.25
        else:
            buffer = abs(upper_edge - lower) * 0.25

        if side == "BUY":
            structural_sl = lower - buffer
        else:
            structural_sl = upper_edge + buffer

        structural_tp = None

        liquidity = safe_dict(
            safe_dict(analysis.get("structure")).get("liquidity")
        )

        pool = None

        if side == "BUY":
            for key in (
                "buy_side_liquidity",
                "equal_highs",
                "upper",
                "high",
            ):
                pool = num(liquidity.get(key))
                if pool is not None:
                    break
        else:
            for key in (
                "sell_side_liquidity",
                "equal_lows",
                "lower",
                "low",
            ):
                pool = num(liquidity.get(key))
                if pool is not None:
                    break

        if (
            pool is not None
            and price is not None
            and (
                (side == "BUY" and pool > price)
                or (side == "SELL" and pool < price)
            )
        ):
            structural_tp = pool
        elif price is not None:
            risk = abs(price - structural_sl)
            if risk > 0:
                if side == "BUY":
                    structural_tp = price + (risk * 2)
                else:
                    structural_tp = price - (risk * 2)

        return structural_sl, structural_tp