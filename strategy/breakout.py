from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    regime_conflicts,
    resolve_price,
    safe_dict,
    upper,
)

# 2026-09-25 repair (verdict pass: PF 0.75 at n=252, gross negative):
# the target now projects 3R instead of 2R so a 1:2 geometry does not
# hand back more in adverse selection than it asks from the market.
TP_R_PROJECTION = 3.0

# Quality floor: corroboration signals required beyond confirmation.
# 2 measured as zero valid candidates on a 12k-candle slice (silent
# retirement); 1 keeps the floor real while the nightly round re-tests.
CORROBORATIONS_REQUIRED = 1


class BreakoutStrategy(BaseStrategy):

    name = "Breakout"

    def evaluate(self, analysis):

        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))
        strength = upper(analysis.get("strength"))
        regime = upper(analysis.get("regime"))

        breakout = safe_dict(analysis.get("breakout"))
        volume = safe_dict(analysis.get("volume"))
        pd = safe_dict(analysis.get("premium_discount"))
        structure = safe_dict(analysis.get("structure"))
        sweep = safe_dict(analysis.get("liquidity_sweep"))
        indicators = safe_dict(analysis.get("indicators"))

        # -------------------------------------------------
        # BREAKOUT DATA
        # -------------------------------------------------

        detected = breakout.get("detected", False)

        direction = upper(
            breakout.get("side", breakout.get("direction"))
        )

        confirmed = breakout.get("confirmed", False)
        retest = breakout.get("retest", False)
        rejection = breakout.get("rejection", False)

        level = breakout.get("level")
        breakout_price = breakout.get("price")
        strength_score = breakout.get("strength")

        # -------------------------------------------------
        # BASIC VALIDATION
        # -------------------------------------------------

        if not detected:
            return make_result(
                self.name,
                reason="No breakout detected",
            )

        if direction not in ("BUY", "SELL"):
            return make_result(
                self.name,
                reason="Breakout direction unclear",
            )

        # A breakout against a confirmed directional regime is more likely
        # to be a liquidity trap than a continuation setup.
        if regime_conflicts(regime, direction):
            return make_result(
                self.name,
                side=direction,
                reason="Breakout conflicts with directional regime",
            )

        # -------------------------------------------------
        # BASE CONFIDENCE
        # -------------------------------------------------

        confidence = 55
        reasons = []

        # -------------------------------------------------
        # BREAKOUT CONFIRMATION
        # -------------------------------------------------

        if confirmed:
            confidence += 15
            reasons.append("Breakout confirmed")
        else:
            confidence -= 5

        # -------------------------------------------------
        # BREAKOUT STRENGTH
        #
        # Supports either numeric strength or labels.
        # -------------------------------------------------

        if isinstance(strength_score, (int, float)):
            if strength_score >= 80:
                confidence += 12
            elif strength_score >= 60:
                confidence += 8
            elif strength_score >= 40:
                confidence += 4
            elif strength_score > 0:
                confidence -= 3
        elif isinstance(strength_score, str):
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

        volume_confirmed = volume.get("confirmed", False)

        if volume_confirmed:
            confidence += 10
            reasons.append("Volume confirmed")

        # -------------------------------------------------
        # RETEST
        # -------------------------------------------------

        if retest:
            confidence += 8
            reasons.append("Retest held")

        # -------------------------------------------------
        # REJECTION
        # -------------------------------------------------

        if rejection:
            confidence += 5

        # -------------------------------------------------
        # TREND ALIGNMENT
        # -------------------------------------------------

        if direction == "BUY":
            if trend == "BULLISH":
                confidence += 8
                reasons.append("Bull trend aligned")
            elif trend == "BEARISH":
                confidence -= 5
        elif direction == "SELL":
            if trend == "BEARISH":
                confidence += 8
                reasons.append("Bear trend aligned")
            elif trend == "BULLISH":
                confidence -= 5

        # -------------------------------------------------
        # MOMENTUM ALIGNMENT
        # -------------------------------------------------

        if direction == "BUY":
            if momentum in ("BULLISH", "STRONG_BULLISH"):
                confidence += 7
                reasons.append("Bull momentum aligned")
            elif momentum == "STRONG_BEARISH":
                confidence -= 7
        elif direction == "SELL":
            if momentum in ("BEARISH", "STRONG_BEARISH"):
                confidence += 7
                reasons.append("Bear momentum aligned")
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

        if regime in ("RANGING", "RANGE"):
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
            and isinstance(breakout_price, (int, float))
        ):
            if direction == "BUY":
                if breakout_price <= level:
                    return make_result(
                        self.name,
                        side=direction,
                        reason=(
                            "BUY breakout did not "
                            "close above breakout level"
                        ),
                    )
            elif direction == "SELL":
                if breakout_price >= level:
                    return make_result(
                        self.name,
                        side=direction,
                        reason=(
                            "SELL breakout did not "
                            "close below breakout level"
                        ),
                    )

        # -------------------------------------------------
        # PREMIUM / DISCOUNT LOCATION
        # -------------------------------------------------

        zone = upper(pd.get("zone"))

        if direction == "BUY":
            if zone == "DISCOUNT":
                confidence += 6
            elif zone == "PREMIUM":
                confidence -= 8
        elif direction == "SELL":
            if zone == "PREMIUM":
                confidence += 6
            elif zone == "DISCOUNT":
                confidence -= 8

        # -------------------------------------------------
        # STRUCTURAL CONFLUENCE
        # -------------------------------------------------

        if structure.get("bos", False):
            confidence += 5
            reasons.append("BOS confirmed")

        if (
            sweep.get("valid", False)
            and upper(sweep.get("direction")) == direction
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
                side=direction,
                confidence=confidence,
                reason="Breakout confirmation too weak",
            )

        # -------------------------------------------------
        # STRUCTURAL STOP / TARGET
        #
        # Stop sits just beyond the broken level, buffered by
        # a fraction of ATR. Target projects TP_R_PROJECTION from
        # entry.
        # -------------------------------------------------

        current_price = resolve_price(analysis)
        atr = indicators.get("atr14")

        structural_sl = None
        structural_tp = None

        if isinstance(level, (int, float)):
            if isinstance(atr, (int, float)) and atr > 0:
                buffer = atr * 0.25
            else:
                buffer = abs(level) * 0.001

            if direction == "BUY":
                structural_sl = level - buffer
            elif direction == "SELL":
                structural_sl = level + buffer

        if (
            structural_sl is not None
            and isinstance(current_price, (int, float))
        ):
            risk = abs(current_price - structural_sl)
            if risk > 0:
                if direction == "BUY":
                    structural_tp = current_price + (
                        risk * TP_R_PROJECTION
                    )
                else:
                    structural_tp = current_price - (
                        risk * TP_R_PROJECTION
                    )

        # -------------------------------------------------
        # QUALITY FLOOR (2026-09-25 repair: the gate passed every
        # confirmed breakout — 25 valid candidates on a 12k-candle
        # slice, PF 0.75 at n=252 over the archive). The strategy only
        # fires when the breakout is CONFIRMED and at least
        # CORROBORATIONS_REQUIRED of the three corroboration signals
        # agree: volume, retest, sweep.
        # -------------------------------------------------

        corroborations = sum(
            (volume_confirmed, retest, bool(sweep.get("valid", False)))
        )
        if not (confirmed and corroborations >= CORROBORATIONS_REQUIRED):
            return make_result(
                self.name,
                side=direction,
                confidence=confidence,
                reason=(
                    "Breakout lacks corroboration "
                    f"({corroborations}/{CORROBORATIONS_REQUIRED} required)"
                ),
                structural_sl=structural_sl,
                structural_tp=structural_tp,
            )

        return make_result(
            self.name,
            valid=True,
            side=direction,
            confidence=confidence,
            reason=", ".join(reasons) if reasons else "Breakout confirmed",
            structural_sl=structural_sl,
            structural_tp=structural_tp,
        )