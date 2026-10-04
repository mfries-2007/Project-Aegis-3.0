"""Keltner Squeeze — channel-coil momentum (09-30 research pass).

Reference: Keltner channel + squeeze momentum — price coiling INSIDE
the Keltner channel (EMA20 ± 1.5 x ATR) while compressing, then
expanding out of the channel with the momentum (Linda Raschke's Keltner
breakout; TTM-squeeze cousins). Unlike the existing Squeeze Breakout
(coil = candle-range vs ATR), this measures the coil against the
channel itself: a squeeze is a close INSIDE a NARROWING channel
followed by a channel-boundary close-through.

Distinction from the existing roster entry (why both can coexist):
- Squeeze Breakout: candle-geometry coil + Bollinger expansion confirm.
- Keltner Squeeze: channel-geometry coil + momentum-direction confirm.
Different detectors fire on different days; the round gates keep
whichever earns.

Geometry: trend geometry, not reversion — stop beyond the channel
opposite side, target 2R (the roster's proven swing/scalp trend shape).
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
CHANNEL_PERIOD = 20          # EMA anchor for the Keltner mid
CHANNEL_ATR = 1.5            # band = EMA ± this x ATR14 (Keltner standard)
COIL_PERIOD = 10             # bars fully inside the channel = a coil
MOMENTUM_MIN = 0.0           # closes[-1] - closes[-10] must exceed this x ATR
MIN_SCORE = 60

# --- Geometry (trend shape) ---------------------------------------------
STOP_ATR_MULT = 1.25
TP_R = 2.0
MIN_STOP_FRACTION = 0.0025   # fee-wall floor (same bar as the roster)


def _ema_series(values, period):
    """EMA per index (None until `period` samples exist) — the coil and
    expansion bars each need their OWN channel, so a single last-value
    EMA would leak the breakout bar's price into the coil check."""
    if len(values) < period:
        return None
    k = 2.0 / (period + 1)
    series = [None] * len(values)
    ema = None
    for i, v in enumerate(values):
        if i == period - 1:
            ema = sum(values[:period]) / period
        elif i > period - 1:
            ema = v * k + ema * (1 - k)
        series[i] = ema
    return series


class KeltnerSqueezeStrategy(BaseStrategy):

    name = "Keltner Squeeze"

    MIN_SCORE = MIN_SCORE

    # Instance-level tunables (module constants mirrored) so the
    # literal per-symbol files actually TAKE EFFECT. Before 2026-10-02
    # evaluate() read the bare module constants, so ETH Keltner
    # Squeeze's TP_R = 2.5 was silently ignored and it traded the
    # shared 2.0 like every other symbol.
    CHANNEL_PERIOD = CHANNEL_PERIOD
    CHANNEL_ATR = CHANNEL_ATR
    COIL_PERIOD = COIL_PERIOD
    MOMENTUM_MIN = MOMENTUM_MIN
    STOP_ATR_MULT = STOP_ATR_MULT
    TP_R = TP_R
    MIN_STOP_FRACTION = MIN_STOP_FRACTION

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        need = self.CHANNEL_PERIOD + self.COIL_PERIOD + 5
        if len(candles) < need:
            return make_result(self.name, reason=f"Need {need}+ candles")

        indicators = safe_dict(analysis.get("indicators"))
        atr = num(indicators.get("atr14"))
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")

        closes = [num(c.get("close")) for c in candles]
        highs = [num(c.get("high")) for c in candles]
        lows = [num(c.get("low")) for c in candles]
        if any(v is None for v in closes + highs + lows):
            return make_result(self.name, reason="Bad candles")

        ema_series = _ema_series(closes, self.CHANNEL_PERIOD)
        if ema_series is None or ema_series[-1] is None:
            return make_result(self.name, reason="EMA warming up")

        # -------------------------------------------------
        # COIL: the last COIL_PERIOD bars before the final one all
        # closed INSIDE the channel (no boundary close-through) —
        # the anti-lookahead rule: the breakout bar is excluded
        # from its own coil (same as Squeeze Breakout / Donchian).
        # -------------------------------------------------
        coil = closes[-(self.COIL_PERIOD + 1) : -1]
        in_channel = all(
            abs(c - ema) <= self.CHANNEL_ATR * atr for c, ema in zip(
                coil,
                [e for e in ema_series[-(self.COIL_PERIOD + 1) : -1]],
            )
        )
        if not in_channel:
            return make_result(
                self.name,
                reason="No coil: channel already expanding",
            )

        # -------------------------------------------------
        # EXPANSION: final bar closes beyond the channel boundary
        # -------------------------------------------------
        ema_now = ema_series[-1]
        upper_channel = ema_now + self.CHANNEL_ATR * atr
        lower_channel = ema_now - self.CHANNEL_ATR * atr
        close = closes[-1]
        if close > upper_channel:
            side = "BUY"
        elif close < lower_channel:
            side = "SELL"
        else:
            return make_result(
                self.name,
                reason="Coiled but no channel expansion yet",
            )

        # -------------------------------------------------
        # MOMENTUM: the expansion must carry direction
        # -------------------------------------------------
        momentum = close - closes[-1 - self.COIL_PERIOD]
        if side == "BUY" and momentum <= self.MOMENTUM_MIN * atr:
            return make_result(
                self.name, side=side, reason="BUY expansion without momentum"
            )
        if side == "SELL" and momentum >= -self.MOMENTUM_MIN * atr:
            return make_result(
                self.name, side=side, reason="SELL expansion without momentum"
            )

        # -------------------------------------------------
        # FEE WALL
        # -------------------------------------------------
        stop_distance = self.STOP_ATR_MULT * atr
        if stop_distance < self.MIN_STOP_FRACTION * close:
            return make_result(
                self.name,
                side=side,
                reason="Stop below the fee-wall floor",
            )

        # -------------------------------------------------
        # CONFIDENCE
        # -------------------------------------------------
        score = ConfidenceScore(40, "squeeze_expansion")
        reasons = [
            f"{self.COIL_PERIOD}-bar channel coil expanded {side}"
        ]
        regime = upper(analysis.get("regime"))
        aligned = (side == "BUY" and regime == "TRENDING_BULL") or (
            side == "SELL" and regime == "TRENDING_BEAR"
        )
        if aligned:
            score.add(20, "regime_aligned")
            reasons.append("Regime aligned")
        elif regime == "RANGING":
            score.add(5, "range_expansion")
        adx = num(indicators.get("adx14"))
        if adx is not None and adx >= 20:
            score.add(12, "adx_support")
            reasons.append(f"ADX {adx:.0f} supports expansion")

        momentum_ratio = abs(momentum) / atr
        if momentum_ratio >= 1.0:
            score.add(8, "momentum_ratio")
            reasons.append(f"expansion {momentum_ratio:.1f} ATR strong")

        confidence = clamp(min(score.total, 86))
        if confidence < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=confidence,
                reason=f"Score {confidence:.0f} below floor {self.MIN_SCORE}",
            )

        if side == "BUY":
            structural_sl = close - stop_distance
            structural_tp = close + self.TP_R * stop_distance
        else:
            structural_sl = close + stop_distance
            structural_tp = close - self.TP_R * stop_distance

        return self._valid(
            side, confidence, "; ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            **score.as_extra(),
        )
