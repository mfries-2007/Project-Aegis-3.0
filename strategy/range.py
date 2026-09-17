from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    safe_dict,
    upper,
)


class RangeStrategy(BaseStrategy):

    name = "Range"

    def evaluate(self, analysis):

        regime = upper(analysis.get("regime"))

        range_data = safe_dict(analysis.get("range"))
        structure = safe_dict(analysis.get("structure"))
        ob = safe_dict(analysis.get("order_block"))
        fvg = safe_dict(analysis.get("fvg"))
        sweep = safe_dict(analysis.get("liquidity_sweep"))
        indicators = safe_dict(analysis.get("indicators"))

        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))
        strength = upper(analysis.get("strength"))

        # -------------------------------------------------
        # RANGE DATA
        # -------------------------------------------------

        detected = range_data.get("detected", False)
        support = range_data.get("support")
        resistance = range_data.get("resistance")
        position = upper(range_data.get("position"))
        confirmed = range_data.get("confirmed", False)
        reaction = range_data.get("reaction", False)
        boundary_strength = range_data.get("boundary_strength", 0)
        range_quality = upper(range_data.get("quality"))

        # -------------------------------------------------
        # RANGE REGIME
        # -------------------------------------------------

        if regime not in ("RANGING", "RANGE"):
            return make_result(
                self.name,
                reason="Market not ranging",
            )

        # -------------------------------------------------
        # RANGE DETECTION
        # -------------------------------------------------

        if not detected:
            return make_result(
                self.name,
                reason="Range structure not detected",
            )

        # -------------------------------------------------
        # RANGE BOUNDARIES
        # -------------------------------------------------

        if support is None or resistance is None:
            return make_result(
                self.name,
                reason="Range boundaries unavailable",
            )

        if resistance <= support:
            return make_result(
                self.name,
                reason="Invalid range boundaries",
            )

        # -------------------------------------------------
        # RANGE POSITION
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
            return make_result(
                self.name,
                reason="Price inside range",
            )

        # -------------------------------------------------
        # BASE CONFIDENCE
        # -------------------------------------------------

        confidence = 55

        # -------------------------------------------------
        # CONFIRMATION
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

        if isinstance(boundary_strength, (int, float)):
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

        if side == "BUY":
            if trend == "BULLISH":
                confidence += 4
            elif trend == "BEARISH":
                confidence -= 5

            if momentum in ("BULLISH", "STRONG_BULLISH"):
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

            if momentum in ("BEARISH", "STRONG_BEARISH"):
                confidence += 5
            elif momentum == "STRONG_BULLISH":
                confidence -= 6

        # A strong trend degrades range reliability.
        if strength == "STRONG":
            confidence -= 8

        # -------------------------------------------------
        # STRUCTURAL CONFLUENCE
        #
        # A range reversal supported by order flow
        # (BOS, order block, FVG, sweep) is far more
        # reliable than a naked boundary touch.
        # -------------------------------------------------

        if structure.get("bos", False):
            confidence += 5

        if (
            ob.get("valid", False)
            and upper(ob.get("direction")) == side
        ):
            confidence += 6

        if (
            fvg.get("valid", False)
            and not fvg.get("filled", False)
            and upper(fvg.get("direction")) == side
        ):
            confidence += 5

        if (
            sweep.get("valid", False)
            and upper(sweep.get("direction")) == side
        ):
            confidence += 5

        # -------------------------------------------------
        # CLAMP
        # -------------------------------------------------

        confidence = clamp(int(confidence), low=0, high=95)

        # -------------------------------------------------
        # HARD QUALITY GATE
        # -------------------------------------------------

        if confidence < self.MIN_CONFIDENCE:
            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason=(
                    f"{reason}, "
                    "but range entry quality is insufficient"
                ),
            )

        # -------------------------------------------------
        # STRUCTURAL STOP / TARGET
        #
        # Stop sits just outside the range boundary,
        # buffered by a fraction of ATR. Target is the
        # opposing range boundary.
        # -------------------------------------------------

        atr = indicators.get("atr14")

        structural_sl = None
        structural_tp = None

        if isinstance(support, (int, float)) and isinstance(
            resistance, (int, float)
        ):
            span = resistance - support

            if isinstance(atr, (int, float)) and atr > 0:
                buffer = atr * 0.25
            else:
                buffer = span * 0.05

            if side == "BUY":
                structural_sl = support - buffer
                structural_tp = resistance
            else:
                structural_sl = resistance + buffer
                structural_tp = support

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=f"{reason}, range reaction confirmed",
            structural_sl=structural_sl,
            structural_tp=structural_tp,
        )