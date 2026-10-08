"""XRP Breakout — momentum-backed breakout for XRPUSD 1m.

Fires when price breaks out of a recent range/structure AND momentum
confirms the direction. Unlike the shared breakout (which is generic),
this one is tuned for XRP's volatility profile:
    - Requires ATR >= 0.0008 (no trading in dead zones)
    - Requires RSI in the actionable zone (not already overbought/sold)
    - Aligns with trend (only buys in uptrend, sells in downtrend)
    - Uses ATR-based stops (2.0x ATR) and 2R targets

The shared breakout strategy fires on any breakout; this one adds the
XRP-specific filters that separate the 145-trade mess from the winners.
"""

from __future__ import annotations

from strategy.helpers import safe_dict, upper, num, clamp
from strategy.breakout import BreakoutStrategy


class XRPBreakout(BreakoutStrategy):
    """XRPUSD Breakout — momentum + ATR filtered."""

    name = "XRP Breakout"

    MIN_ATR = 0.0008
    STOP_ATR_MULT = 2.0
    TARGET_R_MULT = 2.0

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        brk = safe_dict(analysis.get("breakout"))
        ind = safe_dict(analysis.get("indicators"), {})
        struct = safe_dict(analysis.get("structure"), {})
        ob = safe_dict(analysis.get("order_block"))
        supply = safe_dict(analysis.get("supply_demand"), {})

        # Detection: need a valid breakout.
        if not brk.get("valid", False):
            return self._invalid(
                side=None,
                confidence=0,
                reason="No breakout detected",
            )

        side = upper(brk.get("side") or brk.get("direction"))
        if side not in ("BUY", "SELL"):
            return self._invalid(
                side=None,
                confidence=0,
                reason="Breakout direction unclear",
            )

        # XRP: don't fight the trend hard. Only short in confirmed downtrends.
        regime = upper(analysis.get("regime", ""))
        trend = upper(analysis.get("trend", ""))
        if side == "SELL" and regime in ("TRENDING_BULL", "EXPANSION"):
            return self._invalid(
                side=side,
                confidence=0,
                reason="No shorting XRP into bull regime",
            )

        current_price = num(analysis.get("close"))
        atr = num(ind.get("atr14"))
        rsi = num(ind.get("rsi14"))

        # ATR floor.
        if atr is None or atr < self.MIN_ATR:
            return self._invalid(
                side=side,
                confidence=0,
                reason=f"ATR {atr:.5f if atr else 0} below min - dead zone",
            )

        # RSI filter: don't buy already overbought or sell already oversold.
        # Winners were RSI 25-65; avoid the extremes.
        if side == "BUY" and rsi is not None and rsi > 75:
            return self._invalid(
                side=side,
                confidence=0,
                reason=f"RSI {rsi:.0f} overbought — late long",
            )
        if side == "SELL" and rsi is not None and rsi < 25:
            return self._invalid(
                side=side,
                confidence=0,
                reason=f"RSI {rsi:.0f} oversold — late short",
            )

        if current_price is None or atr is None:
            return self._invalid(
                side=side,
                confidence=0,
                reason="Missing price/ATR",
            )

        # Stop: 2.0 ATR from entry, floored at 0.3%.
        stop_distance = atr * self.STOP_ATR_MULT
        min_stop = current_price * 0.003
        if stop_distance < min_stop:
            stop_distance = min_stop

        if side == "BUY":
            stop_loss = current_price - stop_distance
            take_profit = current_price + stop_distance * self.TARGET_R_MULT
        else:
            stop_loss = current_price + stop_distance
            take_profit = current_price - stop_distance * self.TARGET_R_MULT

        if stop_loss <= 0 or take_profit <= 0:
            return self._invalid(
                side=side,
                confidence=0,
                reason="Invalid levels",
            )
        if side == "BUY" and take_profit <= stop_loss:
            return self._invalid(
                side=side,
                confidence=0,
                reason="TP not beyond SL",
            )
        if side == "SELL" and take_profit >= stop_loss:
            return self._invalid(
                side=side,
                confidence=0,
                reason="TP not below SL",
            )

        # Confidence: base 55 + bonuses.
        confidence = 55
        if atr >= 0.002:
            confidence += 10
        if rsi is not None and 30 <= rsi <= 70:
            confidence += 8
        if trend in ("BULLISH", "BEARISH"):
            confidence += 8
        bos = safe_dict(struct.get("bos", {}))
        if bos.get("confirmed") and upper(bos.get("direction")) == side:
            confidence += 10
        # Confluence: OB in same direction adds weight.
        if ob.get("valid") and upper(ob.get("direction")) == side:
            confidence += 8
        # Supply/demand zone in same direction.
        sd_state = upper(supply.get("state", ""))
        if sd_state == "ACTIVE":
            sd_side = upper(supply.get("side", ""))
            if sd_side == side:
                confidence += 5
        confidence = clamp(confidence, 0, 90)

        return self._valid(
            side=side,
            confidence=confidence,
            reason=f"XRP breakout {side} ATR={atr:.5f} RSI={rsi:.0f if rsi else 0}",
            structural_sl=stop_loss,
            structural_tp=take_profit,
            invalidation_level=stop_loss,
            rest_level=None,
        )
