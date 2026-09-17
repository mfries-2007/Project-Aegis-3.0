from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    in_zone,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)


class PullbackStrategy(BaseStrategy):

    name = "Pullback"

    # RSI bands that describe a healthy pullback inside a live trend.
    BUY_RSI_LOW = 35.0
    BUY_RSI_HIGH = 55.0
    SELL_RSI_LOW = 45.0
    SELL_RSI_HIGH = 65.0

    # ------------------------------------------------------------------
    # ENTRY POINT
    # ------------------------------------------------------------------

    def evaluate(self, analysis):

        analysis = safe_dict(analysis)

        regime = upper(analysis.get("regime"))

        if regime not in (
            "TRENDING_BULL",
            "TRENDING_BEAR",
        ):
            return make_result(
                self.name,
                reason="Market not trending",
            )

        indicators = safe_dict(
            analysis.get("indicators")
        )

        rsi = num(indicators.get("rsi14"))
        ema20 = num(indicators.get("ema20"))
        ema50 = num(indicators.get("ema50"))

        if rsi is None or ema20 is None or ema50 is None:
            return make_result(
                self.name,
                reason="Pullback indicators unavailable",
            )

        if regime == "TRENDING_BULL":

            return self._evaluate_buy(
                analysis,
                rsi,
                ema20,
                ema50,
            )

        return self._evaluate_sell(
            analysis,
            rsi,
            ema20,
            ema50,
        )

    # ------------------------------------------------------------------
    # BULLISH PULLBACK
    # ------------------------------------------------------------------

    def _evaluate_buy(self, analysis, rsi, ema20, ema50):

        if not (
            self.BUY_RSI_LOW
            <= rsi
            <= self.BUY_RSI_HIGH
        ):
            return make_result(
                self.name,
                side="BUY",
                reason=(
                    f"RSI {rsi:.1f} outside "
                    "pullback band"
                ),
            )

        score = 30
        reasons = ["RSI pullback"]

        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))
        strength = upper(analysis.get("strength"))

        if trend == "BULLISH":
            score += 20
            reasons.append("Bull trend")
        elif trend == "BEARISH":
            return make_result(
                self.name,
                side="BUY",
                reason="Trend opposes bullish pullback",
            )

        if ema20 > ema50:
            score += 15
            reasons.append("EMA stack bullish")
        else:
            score -= 10

        if momentum in (
            "BULLISH",
            "STRONG_BULLISH",
        ):
            score += 10
            reasons.append("Momentum recovering")
        elif momentum in (
            "BEARISH",
            "STRONG_BEARISH",
        ):
            score -= 5

        if strength in (
            "MODERATE",
            "STRONG",
        ):
            score += 8
            reasons.append("Trend strength confirmed")

        score += self._location_score(
            analysis,
            "BUY",
            reasons,
        )

        return self._finalize(
            analysis,
            "BUY",
            score,
            reasons,
            ema50,
        )

    # ------------------------------------------------------------------
    # BEARISH PULLBACK
    # ------------------------------------------------------------------

    def _evaluate_sell(self, analysis, rsi, ema20, ema50):

        if not (
            self.SELL_RSI_LOW
            <= rsi
            <= self.SELL_RSI_HIGH
        ):
            return make_result(
                self.name,
                side="SELL",
                reason=(
                    f"RSI {rsi:.1f} outside "
                    "pullback band"
                ),
            )

        score = 30
        reasons = ["RSI pullback"]

        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))
        strength = upper(analysis.get("strength"))

        if trend == "BEARISH":
            score += 20
            reasons.append("Bear trend")
        elif trend == "BULLISH":
            return make_result(
                self.name,
                side="SELL",
                reason="Trend opposes bearish pullback",
            )

        if ema20 < ema50:
            score += 15
            reasons.append("EMA stack bearish")
        else:
            score -= 10

        if momentum in (
            "BEARISH",
            "STRONG_BEARISH",
        ):
            score += 10
            reasons.append("Momentum recovering")
        elif momentum in (
            "BULLISH",
            "STRONG_BULLISH",
        ):
            score -= 5

        if strength in (
            "MODERATE",
            "STRONG",
        ):
            score += 8
            reasons.append("Trend strength confirmed")

        score += self._location_score(
            analysis,
            "SELL",
            reasons,
        )

        return self._finalize(
            analysis,
            "SELL",
            score,
            reasons,
            ema50,
        )

    # ------------------------------------------------------------------
    # LOCATION CONFLUENCE
    # ------------------------------------------------------------------

    def _location_score(self, analysis, side, reasons):

        score = 0

        price = resolve_price(analysis)

        pd = safe_dict(
            analysis.get("premium_discount")
        )
        zone = upper(pd.get("zone"))

        expected_zone = (
            "DISCOUNT"
            if side == "BUY"
            else "PREMIUM"
        )

        if zone == expected_zone:
            score += 10
            reasons.append(
                f"{expected_zone.title()} pricing"
            )

        ob = safe_dict(analysis.get("order_block"))

        if (
            ob.get("valid", False)
            and upper(ob.get("direction")) == side
        ):
            if in_zone(
                price,
                num(ob.get("lower")),
                num(ob.get("upper")),
            ):
                score += 10
                reasons.append("Inside order block")
            else:
                score += 5
                reasons.append("Order block aligned")

        fvg = safe_dict(analysis.get("fvg"))

        if (
            fvg.get("valid", False)
            and not fvg.get("filled", False)
            and upper(fvg.get("direction")) == side
        ):
            if in_zone(
                price,
                num(fvg.get("lower")),
                num(fvg.get("upper")),
            ):
                score += 8
                reasons.append("Inside FVG")
            else:
                score += 4
                reasons.append("FVG aligned")

        return score

    # ------------------------------------------------------------------
    # FINALIZATION
    # ------------------------------------------------------------------

    def _finalize(
        self,
        analysis,
        side,
        score,
        reasons,
        ema50,
    ):

        confidence = int(clamp(score, 0, 95))

        if confidence < self.MIN_CONFIDENCE:

            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason="Pullback confirmation too weak",
            )

        structural_sl, structural_tp = self._structural_levels(
            analysis,
            side,
            ema50,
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

    def _structural_levels(self, analysis, side, ema50):

        structure = safe_dict(analysis.get("structure"))
        swings = safe_dict(structure.get("swings"))

        candidates = []

        if ema50 is not None:
            candidates.append(ema50)

        if side == "BUY":
            for swing in swings.get("lows", []) or []:
                level = num(safe_dict(swing).get("price"))
                if level is not None:
                    candidates.append(level)
            if not candidates:
                return None, None
            base = min(candidates)
        else:
            for swing in swings.get("highs", []) or []:
                level = num(safe_dict(swing).get("price"))
                if level is not None:
                    candidates.append(level)
            if not candidates:
                return None, None
            base = max(candidates)

        atr = num(
            safe_dict(analysis.get("indicators")).get("atr14")
        )

        if atr is not None and atr > 0:
            buffer = atr * 0.25
        else:
            buffer = abs(base) * 0.001

        if side == "BUY":
            structural_sl = base - buffer
        else:
            structural_sl = base + buffer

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