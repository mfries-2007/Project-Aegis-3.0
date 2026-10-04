"""VWAP Band Scalp — session-VWAP band reversion (research pass 09-30).

Reference: the intraday VWAP-band mean-reversion family (VWAP ± N x ATR
deviation bands; a staple of documented intraday systems — Session-VWAP
Bollinger variants across the freqtrade/jesse corpora).

Pattern: price stretched to the outer band from the session's volume-
weighted fair value, then showing exhaustion, snaps back toward VWAP.
The band distance in ATR units keeps the trigger comparable across
symbols and vol regimes (raw VWAP distance would be BTC-price-scale
biased).

Why it fits AEGIS: the existing VWAP Reversion is caged to the RANGING
regime and scored 0 trades in rounds 4-6 — the engine exists but never
fires. This scalp version drops the regime cage to RANGING|VOLATILE
(like RSI Reversion), uses the ATR-normalized band instead of a raw
price distance, and demands an RSI exhaustion stamp so the fade only
fires on stretched+rolling, not merely far.

Geometry: the RSI Reversion's high-winrate shape — 1.5x 5m-ATR stop,
1R target (tens-of-minutes holds, fee-survivable).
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

# --- Signal parameters (per-symbol subclasses mould these) ------------
BAND_ATR = 2.5               # entry at VWAP +/- BAND_ATR x ATR14
RSI_EXHAUST_BUY = 30         # RSI14 exhaustion stamp in fade direction
RSI_EXHAUST_SELL = 70
EMA_ANCHOR_PERIOD = 50       # secondary stretch check (shared with RSI rev)
STRETCH_ATR_MIN = 1.0        # price at least this far from EMA anchor
VOL_SPIKE_MULT = 1.4
MIN_SCORE = 60
MAX_SCORE = 86               # MR never out-ranks trend conviction

# --- Geometry (5m-ATR risk, 1R target) ---------------------------------
STOP_ATR_MULT = 1.5
TP_R = 1.0
MAKER_REST_ATR_OFFSET = 0.25   # fade limit: rest 0.25 ATR beyond the band


class VWAPBandScalpStrategy(BaseStrategy):

    name = "VWAP Band Scalp"

    MIN_SCORE = MIN_SCORE

    # Instance-level tunables (module constants mirrored) so
    # StrategyEngine.apply_params can mould them per symbol without
    # forking this file — same pattern as donchian_breakout.py.
    # Without these, get_symbol_params had no valid key to override
    # on this strategy and the per-symbol layer was inert here.
    BAND_ATR = BAND_ATR
    RSI_EXHAUST_BUY = RSI_EXHAUST_BUY
    RSI_EXHAUST_SELL = RSI_EXHAUST_SELL
    STRETCH_ATR_MIN = STRETCH_ATR_MIN
    VOL_SPIKE_MULT = VOL_SPIKE_MULT
    MAX_SCORE = MAX_SCORE
    STOP_ATR_MULT = STOP_ATR_MULT
    TP_R = TP_R
    MAKER_REST_ATR_OFFSET = MAKER_REST_ATR_OFFSET

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        regime = upper(analysis.get("regime"))
        # Same reversion-fuel rule as RSI Reversion: ranges and
        # volatility stretches snap back; trends turn them into knives.
        if regime not in ("RANGING", "RANGE", "VOLATILE"):
            return make_result(
                self.name,
                reason=f"Regime {regime or '?'} not reversion-friendly",
            )

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")
        self._last_price = price

        candles = analysis.get("candles") or []
        if len(candles) < 80:
            return make_result(self.name, reason="Need 80+ candles")

        indicators = safe_dict(analysis.get("indicators"))
        vwap = num(indicators.get("vwap"))
        atr = num(indicators.get("atr14"))
        rsi = num(indicators.get("rsi14"))
        if vwap is None or atr is None or atr <= 0 or rsi is None:
            return make_result(self.name, reason="Missing VWAP/ATR/RSI")

        # -------------------------------------------------
        # Band touch + exhaustion side
        # -------------------------------------------------
        band_distance = self.BAND_ATR * atr
        upper_band = vwap + band_distance
        lower_band = vwap - band_distance

        if price >= upper_band and rsi >= self.RSI_EXHAUST_SELL:
            side = "SELL"
        elif price <= lower_band and rsi <= self.RSI_EXHAUST_BUY:
            side = "BUY"
        else:
            return make_result(
                self.name,
                reason="Inside band or no exhaustion stamp",
            )

        # -------------------------------------------------
        # Secondary stretch: far from the EMA anchor too
        # -------------------------------------------------
        closes = [num(c.get("close")) for c in candles]
        if any(v is None for v in closes):
            return make_result(self.name, reason="Bad closes")
        anchor = self._ema(closes, EMA_ANCHOR_PERIOD)
        if anchor is None:
            return make_result(self.name, reason="EMA anchor warming up")
        stretch_atr = abs(price - anchor) / atr
        if stretch_atr < self.STRETCH_ATR_MIN:
            return make_result(
                self.name,
                reason=f"Stretch {stretch_atr:.2f} ATR below entry bar",
            )

        # -------------------------------------------------
        # Confidence: depth + volume + wick
        # -------------------------------------------------
        score = ConfidenceScore(55.0, "band_stretch")
        reasons = [
            f"VWAP band {abs(price - vwap) / atr:.1f} ATR touched"
        ]
        if abs(price - vwap) >= (self.BAND_ATR + 0.5) * atr:
            score.add(8, "band_stretch")
            reasons.append("deep band excursion")
        if (side == "BUY" and rsi <= 20) or (side == "SELL" and rsi >= 80):
            score.add(6, "extreme_rsi")
            reasons.append(f"RSI {rsi:.0f} extreme")
        vol_now = num(candles[-1].get("volume")) or 0.0
        vol_avg = sum(
            num(c.get("volume")) or 0.0 for c in candles[-31:-1]
        ) / 30.0
        if vol_avg > 0 and vol_now >= self.VOL_SPIKE_MULT * vol_avg:
            score.add(5, "capitulation_volume")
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
                score.add(5, "rejection_wick")
                reasons.append("rejection wick")
            elif side == "SELL" and upper_wick >= 0.6 * rng:
                score.add(5, "rejection_wick")
                reasons.append("rejection wick")
        if regime == "VOLATILE":
            score.add(4, "volatile_tape")
            reasons.append("volatile tape resolves stretches")

        confidence = clamp(min(score.total, self.MAX_SCORE))
        if confidence < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason=f"Score {confidence:.0f} below floor {self.MIN_SCORE}",
            )

        return self._geometry(
            side, confidence, "; ".join(reasons), candles, atr,
            **score.as_extra(),
        )

    # Shared with the RSI engine: 5m-ATR stop, 1R target, structural
    # levels the decision engine prefers over mode defaults.
    def _geometry(self, side, confidence, reason, candles, atr, **parts):
        from decision.risk.scalp_geometry import atr_5m

        price = self._last_price
        atr5 = atr_5m(candles)
        if atr5 is None or atr5 <= 0:
            atr5 = atr
        stop_distance = self.STOP_ATR_MULT * atr5
        if stop_distance <= 0:
            return make_result(self.name, side=side, reason="Degenerate stop")
        if side == "BUY":
            structural_sl = price - stop_distance
            structural_tp = price + self.TP_R * stop_distance
        else:
            structural_sl = price + stop_distance
            structural_tp = price - self.TP_R * stop_distance
        return self._valid(
            side, confidence, reason,
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            # Maker limit just beyond the band touch — the fade level
            # price is most likely to return through.
            rest_level=(
                price - self.MAKER_REST_ATR_OFFSET * atr
                if side == "BUY"else price + self.MAKER_REST_ATR_OFFSET * atr
            ),
            **parts,
        )


    @staticmethod
    def _ema(values, period):
        if len(values) < period:
            return None
        k = 2.0 / (period + 1)
        ema = sum(values[:period]) / period
        for v in values[period:]:
            ema = v * k + ema * (1 - k)
        return ema
