from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    num,
    regime_conflicts,
    resolve_price,
    safe_dict,
    upper,
)


class OrderBlockStrategy(BaseStrategy):

    name = "Order Block"

    VALID_QUALITIES = (
        "GOOD",
        "HIGH",
        "VERY_HIGH",
        "INSTITUTIONAL",
    )

    def evaluate(self, analysis):

        analysis = safe_dict(analysis)

        ob = safe_dict(analysis.get("order_block"))
        sd = safe_dict(analysis.get("supply_demand"))

        # -------------------------------------------------
        # DETECTION
        # -------------------------------------------------

        if not ob.get("valid", False):
            return make_result(
                self.name,
                reason=ob.get("reason", "No order block detected"),
            )

        side = upper(ob.get("direction"))

        if side not in ("BUY", "SELL"):
            return make_result(
                self.name,
                reason="Order block direction unclear",
            )

        # -------------------------------------------------
        # REGIME ALIGNMENT
        # -------------------------------------------------

        regime = upper(analysis.get("regime"))

        if regime_conflicts(regime, side):
            return make_result(
                self.name,
                side=side,
                reason="Order block conflicts with directional regime",
            )

        # -------------------------------------------------
        # MITIGATION
        # -------------------------------------------------

        if ob.get("mitigated", False):
            return make_result(
                self.name,
                side=side,
                reason="Order block already mitigated",
            )

        # -------------------------------------------------
        # QUALITY GATE
        # -------------------------------------------------

        quality = upper(ob.get("quality"))

        if quality not in self.VALID_QUALITIES:
            return make_result(
                self.name,
                side=side,
                reason=(
                    "Order block quality too weak "
                    f"({quality or 'UNKNOWN'})"
                ),
            )

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------

        confidence = 55
        reasons = [f"{quality.title()} order block"]

        if ob.get("fresh", False):
            confidence += 10
            reasons.append("Fresh zone")
        else:
            confidence -= 10

        if ob.get("impulse", False):
            confidence += 15
            reasons.append("Impulse leg")

        strength = ob.get("strength", 0)

        if isinstance(strength, (int, float)):
            if strength >= 80:
                confidence += 12
            elif strength >= 60:
                confidence += 8
            elif strength >= 40:
                confidence += 4

        detector_score = ob.get("score", 0)

        if isinstance(detector_score, (int, float)):
            confidence += min(int(detector_score), 10)

        # -------------------------------------------------
        # TREND / MOMENTUM ALIGNMENT
        # -------------------------------------------------

        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))

        if side == "BUY":
            if trend == "BULLISH":
                confidence += 8
                reasons.append("Bull trend aligned")
            if momentum in ("BULLISH", "STRONG_BULLISH"):
                confidence += 6
                reasons.append("Bull momentum aligned")
        else:
            if trend == "BEARISH":
                confidence += 8
                reasons.append("Bear trend aligned")
            if momentum in ("BEARISH", "STRONG_BEARISH"):
                confidence += 6
                reasons.append("Bear momentum aligned")

        # -------------------------------------------------
        # SUPPLY / DEMAND CONFLUENCE
        # -------------------------------------------------

        state = upper(sd.get("state"))

        if state == "ACTIVE":

            supply = safe_dict(sd.get("supply"))
            demand = safe_dict(sd.get("demand"))

            if side == "BUY" and demand:
                confidence += 6
                reasons.append("Demand zone active")
            elif side == "SELL" and supply:
                confidence += 6
                reasons.append("Supply zone active")

        confidence = int(clamp(confidence, 0, 95))

        if confidence < self.MIN_CONFIDENCE:
            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason="Order block confirmation too weak",
            )

        structural_sl, structural_tp = self._structural_levels(
            analysis,
            side,
            ob,
        )

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=", ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            invalidation_level=structural_sl,
        )

    # ------------------------------------------------------------------
    # STRUCTURAL LEVELS
    # ------------------------------------------------------------------

    def _structural_levels(self, analysis, side, ob):

        lower = num(ob.get("lower"))
        upper_edge = num(ob.get("upper"))

        if lower is None or upper_edge is None:
            return None, None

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

        price = resolve_price(analysis)

        if price is not None:
            risk = abs(price - structural_sl)
            if risk > 0:
                if side == "BUY":
                    structural_tp = price + (risk * 2)
                else:
                    structural_tp = price - (risk * 2)

        return structural_sl, structural_tp