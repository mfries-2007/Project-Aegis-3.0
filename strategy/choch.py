from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    num,
    regime_conflicts,
    resolve_price,
    safe_dict,
    side_from_labels,
    upper,
)


class CHOCHStrategy(BaseStrategy):

    name = "CHOCH"

    def evaluate(self, analysis):

        analysis = safe_dict(analysis)

        choch = safe_dict(analysis.get("choch"))
        bos = safe_dict(analysis.get("bos"))

        # -------------------------------------------------
        # CONFIRMATION
        # -------------------------------------------------

        if not choch.get("confirmed", False):
            return make_result(
                self.name,
                reason=choch.get(
                    "reason",
                    "No change of character confirmed",
                ),
            )

        side = side_from_labels(choch.get("direction"))

        if side not in ("BUY", "SELL"):
            return make_result(
                self.name,
                reason="CHoCH direction unclear",
            )

        # -------------------------------------------------
        # REGIME ALIGNMENT
        # -------------------------------------------------

        regime = upper(analysis.get("regime"))

        if regime_conflicts(regime, side):
            return make_result(
                self.name,
                side=side,
                reason="CHoCH conflicts with directional regime",
            )

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------

        confidence = 55
        reasons = ["Change of character confirmed"]

        if bos.get("confirmed", False):
            confidence += 10
            reasons.append("BOS confirmed")

        strength = choch.get("strength", 0)

        if isinstance(strength, (int, float)):
            if strength >= 80:
                confidence += 12
            elif strength >= 60:
                confidence += 8
            elif strength >= 40:
                confidence += 4

        quality = upper(choch.get("quality"))

        if quality in ("HIGH", "VERY_HIGH", "STRONG"):
            confidence += 8
            reasons.append(f"{quality.title()} quality")
        elif quality in ("LOW", "WEAK"):
            confidence -= 8

        detector_score = choch.get("score", 0)

        if isinstance(detector_score, (int, float)):
            confidence += min(int(detector_score), 10)

        # -------------------------------------------------
        # VOLUME CONFIRMATION
        # -------------------------------------------------

        volume = safe_dict(analysis.get("volume"))

        if volume.get("confirmed", False):
            confidence += 8
            reasons.append("Volume confirmed")

        # -------------------------------------------------
        # TREND TRANSITION
        # -------------------------------------------------

        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))

        if side == "BUY":
            if trend == "BULLISH":
                confidence += 8
                reasons.append("Bull trend aligned")
            elif trend == "BEARISH":
                confidence -= 5
            if momentum in ("BULLISH", "STRONG_BULLISH"):
                confidence += 6
        else:
            if trend == "BEARISH":
                confidence += 8
                reasons.append("Bear trend aligned")
            elif trend == "BULLISH":
                confidence -= 5
            if momentum in ("BEARISH", "STRONG_BEARISH"):
                confidence += 6

        confidence = int(clamp(confidence, 0, 95))

        if confidence < self.MIN_CONFIDENCE:
            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason="CHoCH confirmation too weak",
            )

        structural_sl, structural_tp = self._structural_levels(
            analysis,
            side,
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
    #
    # The stop sits beyond the CHoCH pivot swing.
    # ------------------------------------------------------------------

    def _structural_levels(self, analysis, side):

        structure = safe_dict(analysis.get("structure"))
        swings = safe_dict(structure.get("swings"))

        pivot = None

        if side == "BUY":
            for swing in swings.get("lows", []) or []:
                level = num(safe_dict(swing).get("price"))
                if level is not None:
                    pivot = level
        else:
            for swing in swings.get("highs", []) or []:
                level = num(safe_dict(swing).get("price"))
                if level is not None:
                    pivot = level

        if pivot is None:
            return None, None

        atr = num(
            safe_dict(analysis.get("indicators")).get("atr14")
        )

        if atr is not None and atr > 0:
            buffer = atr * 0.25
        else:
            buffer = abs(pivot) * 0.001

        if side == "BUY":
            structural_sl = pivot - buffer
        else:
            structural_sl = pivot + buffer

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