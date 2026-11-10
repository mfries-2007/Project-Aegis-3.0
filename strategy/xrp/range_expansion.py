"""XRP — range expansion breakout.

MODEL
-----
1-minute range (high - low) is a volatility estimator that does not assume
a return distribution. When a bar's range is a large multiple of its own
median range, the market has transitioned from compression to expansion --
the signature of a participant arriving rather than of noise. Volatility
itself is autocorrelated (the same clustering GARCH describes), so an
expansion bar is more likely than chance to be followed by continuation.

Trade: enter on the close of an expansion bar in the direction of that
bar's body, stop beyond the bar's own range, target a multiple of it.

This is the one strategy in the set with no distributional assumption at
all -- deliberately, because XRP's 1m returns are fat-tailed enough that
sigma-based models understate the tails.
"""

from __future__ import annotations

import statistics

from strategy.base_strategy import BaseStrategy
from strategy.helpers import make_result, resolve_price, safe_dict
from strategy.math_kernel import fee_floor

LOOKBACK = 120


class XRPRangeExpansion(BaseStrategy):

    name = "XRP Range Expansion"

    MULT = 5.5                 # measured: 3.0 lost $45.35/90d; 5.5 lost $10.97
    STOP_MULT = 2.0
    TP_MULT = 5.0
    FEE_MULT = 8.0

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if len(candles) < LOOKBACK + 1:
            return make_result(self.name, reason="Not enough history")

        rows = candles[-(LOOKBACK + 1):]
        prior = rows[:-1]
        bar = rows[-1]

        try:
            high = float(bar["high"])
            low = float(bar["low"])
            open_ = float(bar["open"])
            close = float(bar["close"])
        except (KeyError, TypeError, ValueError):
            return make_result(self.name, reason="Unreadable last candle")

        ranges = []
        for row in prior:
            try:
                ranges.append(float(row["high"]) - float(row["low"]))
            except (KeyError, TypeError, ValueError):
                return make_result(self.name, reason="Unreadable history")
        median_range = statistics.median(ranges)
        if median_range <= 0:
            return make_result(self.name, reason="Degenerate median range")

        current_range = high - low
        if current_range < self.MULT * median_range:
            return make_result(
                self.name,
                reason=(
                    f"Range {current_range/median_range:.2f}x median, "
                    f"below {self.MULT}x"
                ),
            )

        body = close - open_
        if body == 0:
            return make_result(self.name, reason="Doji expansion bar")

        side = "BUY" if body > 0 else "SELL"
        sign = 1.0 if side == "BUY" else -1.0

        floor_distance = fee_floor(price, self.FEE_MULT)
        if self.TP_MULT * current_range < floor_distance:
            return make_result(
                self.name, reason="Expansion too small to clear the fee"
            )

        expansion = current_range / median_range
        confidence = 70.0 + min(18.0, (expansion - self.MULT) * 8.0)
        confidence = max(60.0, min(95.0, confidence))

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=f"{expansion:.2f}x median range expansion",
            structural_sl=price - sign * (self.STOP_MULT * current_range),
            structural_tp=price + sign * (self.TP_MULT * current_range),
        )
