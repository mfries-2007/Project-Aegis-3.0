"""XRP Channel Breakout - Donchian channel breakout scalp strategy.

Complements Kalman mean reversion: trades breakouts above/below the
N-period Donchian channel instead of fading to fair value. Fires in
trending regimes where mean reversion sits out.
"""

from __future__ import annotations

from strategy.helpers import make_result
from strategy.xrp_scalp.filters import volatility_filter, liquidation_guard, fee_guard
from decision.risk.maker_entry import decide as maker_decide

CHANNEL_PERIOD = 20
STOP_ATR_MULT = 1.5
TP_R = 2.0
MIN_STOP_FRACTION = 0.0040  # 0.40% minimum stop (fee share <= 20% with maker entry)
MAX_LOTS_START = 10         # 10 lots until balance reaches $5
MAX_LOTS_SCALED = 40        # 40 lots after $5
LEVERAGE = 100
MIN_CONFIDENCE = 65
MAX_HOLD_MINUTES = 10       # quick in/out - forced exit after 10 minutes
FEE_RATE = 0.00059          # XRP taker fee with GST
VOLATILITY_MIN = 0.0001
VOLATILITY_MAX = 0.010
COOLDOWN_CANDLES = 5        # Don't signal within N candles of last signal


class XRPChannelBreakout:
    name = "XRP Channel Breakout"
    MIN_CONFIDENCE = 65

    def __init__(self):
        self.candle_count = 0
        self.last_signal_candle = -999

    def evaluate(self, analysis):
        """Evaluate XRP Channel Breakout signal at current candle."""
        candles = analysis.get("candles", [])
        if len(candles) < CHANNEL_PERIOD + 5:
            return make_result(self.name, valid=False, side=None, reason="insufficient data")

        i = len(candles) - 1
        close = float(candles[-1]['close'])
        highs = [float(c['high']) for c in candles]
        lows = [float(c['low']) for c in candles]
        indicators = analysis.get("indicators", {})
        regime = str(analysis.get("regime", "")).upper()

        # Cooldown: don't signal on adjacent candles
        if i - self.last_signal_candle < COOLDOWN_CANDLES:
            return make_result(self.name, valid=False, side=None, reason="cooldown")

        # Donchian channel breakout
        channel_high = max(highs[i - CHANNEL_PERIOD:i])
        channel_low = min(lows[i - CHANNEL_PERIOD:i])

        atr = indicators.get("atr14", close * 0.002)
        if atr is None or atr <= 0:
            atr = close * 0.002

        side = None
        confidence = 70
        reasons = []

        # BUY breakout: price above channel high
        if close > channel_high:
            side = "BUY"
            reasons.append(f"Channel breakout BUY: close={close:.4f} > high={channel_high:.4f}")
        # SELL breakout: price below channel low
        elif close < channel_low:
            side = "SELL"
            reasons.append(f"Channel breakout SELL: close={close:.4f} < low={channel_low:.4f}")

        if side is None:
            return make_result(self.name, valid=False, side=None, reason="no breakout")

        # Regime filter: only trade breakouts in trending regimes
        is_trending = regime in ("TRENDING_BULL", "TRENDING_BEAR")
        if not is_trending:
            return make_result(self.name, valid=False, side=None, reason="not trending")

        # Volatility filter
        vol_ok, vol_reason = volatility_filter(candles, atr_pct_min=VOLATILITY_MIN, atr_pct_max=VOLATILITY_MAX)
        if not vol_ok:
            return make_result(self.name, valid=False, side=None, reason=vol_reason)

        # Stop and target
        stop_distance = max(STOP_ATR_MULT * atr, MIN_STOP_FRACTION * close)
        if side == "BUY":
            stop_loss = close - stop_distance
            take_profit = close + TP_R * stop_distance
        else:
            stop_loss = close + stop_distance
            take_profit = close - TP_R * stop_distance

        # Fee guard
        fee_ok, fee_reason = fee_guard(close, stop_loss, take_profit, fee_rate=FEE_RATE,
                                       lots=MAX_LOTS_START, max_fee_share=0.21, maker=True)
        if not fee_ok:
            return make_result(self.name, valid=False, side=None, reason=fee_reason)

        # Liquidation guard
        balance = analysis.get("balance", 2.0)
        liq_ok, liq_reason = liquidation_guard(close, stop_loss, leverage=LEVERAGE,
                                                balance=balance, lots=MAX_LOTS_START)
        if not liq_ok:
            return make_result(self.name, valid=False, side=None, reason=liq_reason)

        # Maker entry at channel level
        maker_level = channel_high if side == "BUY" else channel_low
        verdict = maker_decide(side=side, level=maker_level, price=close, atr=atr)
        rest_level = None
        if verdict.get("action") == "MAKER_REST":
            rest_level = verdict.get("limit_price")

        # Position sizing
        lots = MAX_LOTS_SCALED if balance >= 5.0 else MAX_LOTS_START
        confidence = min(95, max(50, int(confidence)))
        self.last_signal_candle = i

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=" | ".join(reasons),
            structural_sl=stop_loss,
            structural_tp=take_profit,
            rest_level=rest_level,
            lots=lots,
            leverage=LEVERAGE,
            max_hold_minutes=MAX_HOLD_MINUTES,
            channel_high=channel_high,
            channel_low=channel_low,
            atr=atr,
            stop_distance_pct=stop_distance / close,
            fee_rate=FEE_RATE,
            regime=regime,
        )
