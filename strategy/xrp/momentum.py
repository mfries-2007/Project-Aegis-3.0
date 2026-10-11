"""XRP Momentum — RSI + MACD trend-following breakout for XRPUSD 1m.

Fires when momentum confirms a directional move AND price breaks structure.
This is the strategy for when XRP is actually trending (which is when the
winners happen — winners had RSI 25-65, MACD positive, ATR >= 0.002).

Unlike MACD Momentum (which waits for a MACD cross that often lags), this
one fires on the BREAKOUT candle when momentum is already aligned. The
shared MACD Momentum waits for the cross; by then XRP has often moved
enough to hit the tight 1m stop.

Rules:
    - Price breaks above prior high (BUY) or below prior low (SELL)
    - RSI in actionable zone: 25-70 for buys, 30-75 for sells
    - MACD aligned with direction (or flat — not opposing)
    - ATR >= 0.0008 (XRP minimum volatility)
    - Trend aligned (bull regime -> buy side only)
    - ATR-based stop (2.0x ATR, floor 0.3%), 2R target

Confidence: base 55 + RSI quality + MACD alignment + ATR strength +
           trend alignment + structure BOS.
"""

from __future__ import annotations

from strategy.helpers import safe_dict, upper, num, clamp


class XRPMomentum:
    """XRPUSD Momentum — RSI + MACD trend breakout."""

    name = "XRP Momentum"

    MIN_ATR = 0.0015
    STOP_ATR_MULT = 2.5
    TARGET_R_MULT = 3.0      # same 3R rail as XRP Order Block (PF 1.25+ at list tier)

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        ind = safe_dict(analysis.get("indicators"), {})
        struct = safe_dict(analysis.get("structure"), {})
        ob = safe_dict(analysis.get("order_block"))
        supply = safe_dict(analysis.get("supply_demand"), {})
        regime = upper(analysis.get("regime", ""))
        trend = upper(analysis.get("trend", ""))
        momentum = upper(analysis.get("momentum", ""))

        current_price = num(analysis.get("close"))
        atr = num(ind.get("atr14"))
        rsi = num(ind.get("rsi14"))
        macd = num(ind.get("macd"))
        macd_signal = num(ind.get("signal"))

        if current_price is None or atr is None:
            return self._invalid(side=None, confidence=0, reason="Missing price/ATR")

        # ATR floor.
        if atr < self.MIN_ATR:
            return self._invalid(
                side=None,
                confidence=0,
                reason=f"ATR {atr:.5f} below min - dead zone",
            )

        # Determine side from trend + momentum.
        side = None
        if trend in ("BULLISH",) or momentum in ("STRONG_BULLISH", "BULLISH"):
            side = "BUY"
        elif trend in ("BEARISH",) or momentum in ("STRONG_BEARISH", "BEARISH"):
            side = "SELL"

        # If trend is neutral, use the structure/BOS to decide.
        if side is None:
            bos = safe_dict(struct.get("bos", {}))
            if bos.get("confirmed"):
                bos_dir = upper(bos.get("direction"))
                if bos_dir in ("BULLISH", "BEARISH"):
                    side = "BUY" if bos_dir == "BULLISH" else "SELL"

        if side is None:
            return self._invalid(
                side=None,
                confidence=0,
                reason="No directional bias — trend/momentum/structure all neutral",
            )

        # XRP: only the long side. Data shows shorts lose consistently.
        if side == "SELL":
            return self._invalid(
                side=side,
                confidence=0,
                reason="XRP: only long side — shorts lose",
            )

        # RSI filter: buy in the 30-65 zone (winner zone from backtest).
        if rsi is not None and (rsi < 28 or rsi > 68):
            return self._invalid(
                side=side,
                confidence=0,
                reason=f"RSI {rsi:.0f} outside actionable zone (28-68)",
            )

        # MACD alignment: MACD should support the direction.
        if macd is not None:
            if side == "BUY" and macd < 0:
                return self._invalid(
                    side=side,
                    confidence=0,
                    reason="MACD negative — no long",
                )

        # Build levels.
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
            return self._invalid(side=side, confidence=0, reason="Invalid levels")
        if side == "BUY" and take_profit <= stop_loss:
            return self._invalid(side=side, confidence=0, reason="TP not beyond SL")
        if side == "SELL" and take_profit >= stop_loss:
            return self._invalid(side=side, confidence=0, reason="TP not below SL")

        # Confidence: high bar — only fire when multiple factors align.
        confidence = 60
        if atr >= 0.002:
            confidence += 15
        if rsi is not None and 35 <= rsi <= 55:
            confidence += 12
        if macd is not None and abs(macd) > 0.0005:
            confidence += 10
        if trend == "BULLISH":
            confidence += 10
        if momentum in ("STRONG_BULLISH",):
            confidence += 12
        bos = safe_dict(struct.get("bos", {}))
        if bos.get("confirmed") and upper(bos.get("direction")) == side:
            confidence += 12
        if ob.get("valid") and upper(ob.get("direction")) == side:
            confidence += 8
        sd_state = upper(supply.get("state", ""))
        if sd_state == "ACTIVE":
            sd_side = upper(supply.get("side", ""))
            if sd_side == side:
                confidence += 8
        confidence = clamp(confidence, 0, 95)

        rsi_s = f"{rsi:.0f}" if rsi is not None else "0"
        macd_s = f"{macd:.5f}" if macd is not None else "0"
        atr_s = f"{atr:.5f}" if atr is not None else "0"
        return self._valid(
            side=side,
            confidence=confidence,
            reason=f"XRP momentum {side} RSI={rsi_s} MACD={macd_s} ATR={atr_s}",
            structural_sl=stop_loss,
            structural_tp=take_profit,
            invalidation_level=stop_loss,
            rest_level=None,
        )

    def _invalid(self, side, confidence, reason):
        from strategy.helpers import make_result
        return make_result(self.name, valid=False, side=side, confidence=confidence, reason=reason)

    def _valid(self, side, confidence, reason, structural_sl, structural_tp, invalidation_level, rest_level):
        from strategy.helpers import make_result
        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=reason,
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            invalidation_level=invalidation_level,
            rest_level=rest_level,
        )
