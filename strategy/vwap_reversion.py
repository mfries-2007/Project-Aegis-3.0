"""
VWAP Reversion strategy.

Fades stretched moves back to VWAP in ranging markets. It is the
mean-reversion complement to Breakout: it wants the thing Breakout
hates (RANGING + exhaustion) and is designed to harvest the bounce
that the fee model says small targets cannot pay for — hence a
1.5R minimum target and ATR-scaled stop.
"""

from strategy.base_strategy import BaseStrategy
from strategy.confidence_score import ConfidenceScore
from strategy.helpers import (
    clamp,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)


class VWAPReversionStrategy(BaseStrategy):

    name = "VWAP Reversion"

    MIN_SCORE = 60

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        regime = upper(analysis.get("regime"))
        if regime not in ("RANGING", "RANGE"):
            return make_result(
                self.name,
                reason="VWAP reversion needs a ranging regime",
            )

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        indicators = safe_dict(analysis.get("indicators"))
        vwap = num(indicators.get("vwap"))
        atr = num(indicators.get("atr14"))
        rsi = num(indicators.get("rsi14"))
        if vwap is None or atr is None or atr <= 0 or rsi is None:
            return make_result(self.name, reason="Missing VWAP/ATR/RSI")

        stretch = price - vwap
        stretch_atr = stretch / atr
        if abs(stretch_atr) < 1.0:
            return make_result(
                self.name,
                reason=f"Stretch {stretch_atr:.2f} ATR below entry bar",
            )

        side = "SELL" if stretch > 0 else "BUY"
        bullish = stretch < 0  # below VWAP -> long reversion

        # -------------------------------------------------
        # EXHAUSTION CONFIRMATION
        # -------------------------------------------------

        score = ConfidenceScore(55, "vwap_stretch")  # stretched >= 1 ATR from VWAP is the base case
        reasons = [
            f"{abs(stretch_atr):.2f} ATR {'above' if stretch > 0 else 'below'} VWAP"
        ]

        if bullish and rsi <= 30:
            score.add(25, "rsi_oversold")
            reasons.append("RSI oversold")
        elif bullish and rsi <= 40:
            score.add(12, "rsi_weak")
            reasons.append("RSI weak")
        elif not bullish and rsi >= 70:
            score.add(25, "rsi_overbought")
            reasons.append("RSI overbought")
        elif not bullish and rsi >= 60:
            score.add(12, "rsi_strong")
            reasons.append("RSI strong")
        else:
            return make_result(
                self.name,
                side=side,
                reason="RSI does not confirm exhaustion",
            )

        # -------------------------------------------------
        # LOCATION: better entries sit further from VWAP
        # -------------------------------------------------

        if abs(stretch_atr) >= 2.0:
            score.add(15, "deep_stretch")
            reasons.append("Deep stretch (>= 2 ATR)")
        elif abs(stretch_atr) >= 1.5:
            score.add(8, "moderate_stretch")
        # WICK REJECTION (exhaustion signature on the last candle)
        # -------------------------------------------------

        candles = safe_dict(analysis).get("candles") or []
        if candles:
            last = candles[-1]
            high, low = num(last.get("high")), num(last.get("low"))
            body = abs(num(last.get("close"), price) - num(last.get("open"), price))
            wick = (high - low) - body if high and low else None
            if wick and body and wick >= 2 * body:
                score.add(5, "rejection_wick")
                reasons.append("Rejection wick")

        if score.total < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=clamp(score.total),
                reason=f"Score {score} below floor {self.MIN_SCORE}",
            )

        sl_dist = max(0.75 * atr, abs(stretch) * 0.5)
        structural_sl = price - side_sign(side) * sl_dist
        structural_tp = price + side_sign(side) * (1.5 * sl_dist)

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=clamp(score.total),
            reason="; ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            **score.as_extra(),
        )


def side_sign(side):
    return 1.0 if side == "BUY" else -1.0
