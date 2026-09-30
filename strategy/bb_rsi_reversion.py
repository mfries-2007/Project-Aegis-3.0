"""Bollinger RSI Reversion — the classic bands+RSI scalp (09-30 research).

Reference: Bollinger-band mean reversion with an RSI filter — the most
documented high-trade-count reversion pattern in the retail quant
corpus (freqtrade community strategies, backtrader samples, dozens of
TradingView scripts). Canonical: close outside the 20/2 band + RSI in
the opposing extreme, enter on the close back toward the band, exit at
the mid-band (SMA20).

Why a second reversion engine next to RSI(2): they disagree ON PURPOSE.
RSI(2) fires on 2-bar stretch (fastest, most trades); BB+RSI fires on
band breaches — a slower, deeper excursion. Together they cover two
timescales of the same edge family; whichever survives backtests
carries the scalp roster, the other gets retired by the gates.

Exit honesty: this class targets the BAND MID, not a fixed R. The
strategy emits structural levels with SL outside the band and TP at
the mid — the classic geometry — with a fee-wall sanity check; if the
mid is too close to pay fees the trade is skipped (no fake R-geometry).
"""

from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)

# --- Signal parameters (per-symbol subclasses mould these) ------------
BB_PERIOD = 20               # matches indicators/bollinger.py payload
RSI_FILTER_BUY = 35          # RSI14 opposing the breach
RSI_FILTER_SELL = 65
MIN_BREACH_ATR = 0.25        # close must clear the band by this x ATR
VOL_SPIKE_MULT = 1.4
MIN_SCORE = 60
MAX_SCORE = 86

# --- Geometry -----------------------------------------------------------
STOP_BAND_PAD = 0.6          # SL = band + this x ATR beyond the breach
FEE_WALL_FRACTION = 0.0025   # min stop distance (same floor as roster)


class BollingerRSIReversionStrategy(BaseStrategy):

    name = "BB RSI Reversion"

    MIN_SCORE = MIN_SCORE

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        regime = upper(analysis.get("regime"))
        if regime not in ("RANGING", "RANGE", "VOLATILE"):
            return make_result(
                self.name,
                reason=f"Regime {regime or '?'} not reversion-friendly",
            )

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if len(candles) < 80:
            return make_result(self.name, reason="Need 80+ candles")

        indicators = safe_dict(analysis.get("indicators"))
        bollinger = safe_dict(indicators.get("bollinger"))
        band_upper = num(bollinger.get("upper"))
        band_lower = num(bollinger.get("lower"))
        band_mid = num(bollinger.get("middle"))
        atr = num(indicators.get("atr14"))
        rsi = num(indicators.get("rsi14"))
        if None in (band_upper, band_lower, band_mid, atr) or atr <= 0 or rsi is None:
            return make_result(self.name, reason="Missing Bollinger/ATR/RSI")

        # -------------------------------------------------
        # Band breach + RSI filter
        # -------------------------------------------------
        if price >= band_upper and rsi >= RSI_FILTER_SELL:
            side = "SELL"
        elif price <= band_lower and rsi <= RSI_FILTER_BUY:
            side = "BUY"
        else:
            return make_result(
                self.name,
                reason="No band breach with RSI filter",
            )

        breach = abs(price - (band_upper if side == "SELL" else band_lower))
        if breach < MIN_BREACH_ATR * atr:
            return make_result(
                self.name,
                side=side,
                reason=f"Breach {breach / atr:.2f} ATR too shallow",
            )

        # -------------------------------------------------
        # Confidence: depth + volume + wick
        # -------------------------------------------------
        score = 55.0
        reasons = [
            f"band breach {breach / atr:.2f} ATR, RSI {rsi:.0f}"
        ]
        if (side == "BUY" and rsi <= 25) or (side == "SELL" and rsi >= 75):
            score += 7
            reasons.append("deep RSI filter")
        vol_now = num(candles[-1].get("volume")) or 0.0
        vol_avg = sum(
            num(c.get("volume")) or 0.0 for c in candles[-31:-1]
        ) / 30.0
        if vol_avg > 0 and vol_now >= VOL_SPIKE_MULT * vol_avg:
            score += 5
            reasons.append("capitulation volume")
        bar = candles[-1]
        rng = (num(bar.get("high")) or 0.0) - (num(bar.get("low")) or 0.0)
        if rng > 0:
            body_low = max(
                num(bar.get("open")) or 0.0, num(bar.get("close")) or 0.0
            )
            lower_wick = body_low - (num(bar.get("low")) or 0.0)
            upper_wick = (num(bar.get("high")) or 0.0) - body_low
            if side == "BUY" and lower_wick >= 0.6 * rng:
                score += 5
                reasons.append("rejection wick")
            elif side == "SELL" and upper_wick >= 0.6 * rng:
                score += 5
                reasons.append("rejection wick")
        if regime == "VOLATILE":
            score += 4
            reasons.append("volatile tape resolves stretches")

        confidence = clamp(min(score, MAX_SCORE))
        if confidence < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason=f"Score {confidence:.0f} below floor {self.MIN_SCORE}",
            )

        # -------------------------------------------------
        # Geometry: SL beyond the breach, TP at the band mid.
        # Fee-wall floor: if the mid-target is smaller than the
        # stop distance (R < 1) the trade cannot pay for itself —
        # skipped honestly rather than re-geometried.
        # -------------------------------------------------
        stop_distance = breach + STOP_BAND_PAD * atr
        if stop_distance < FEE_WALL_FRACTION * price:
            return make_result(
                self.name,
                side=side,
                reason="Stop below the fee-wall floor",
            )
        target_distance = abs(price - band_mid)
        if target_distance < stop_distance:
            return make_result(
                self.name,
                side=side,
                reason=(
                    f"Band-mid target {target_distance:.5f} < risk "
                    f"{stop_distance:.5f} — fee wall"
                ),
            )
        if side == "BUY":
            structural_sl = price - stop_distance
            structural_tp = price + target_distance
        else:
            structural_sl = price + stop_distance
            structural_tp = price - target_distance

        return self._valid(
            side, confidence, "; ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
        )
