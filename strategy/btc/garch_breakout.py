"""BTC — GARCH(1,1) volatility-normalised breakout.

MODEL
-----
A raw "price moved X" threshold is meaningless because the same X is noise
in one volatility regime and a genuine impulse in another. GARCH(1,1)
gives a conditional volatility that reacts to recent shocks and decays:

    sigma^2_t = w + a * r^2_{t-1} + b * sigma^2_{t-1}

The persistence sum (a + b) is the model's statement that volatility
clusters. The trade requires BOTH:
  1. a move larger than k conditional sigmas (the impulse is unusual for
     THIS regime), and
  2. persistence >= 0.9 (the regime actually clusters, so continuation has
     a mechanism rather than being a one-tick spike).

EXIT
----
Stop 1.5 sigma-units, target 3.0 -- a 2R geometry, because a breakout that
pays less than 2R cannot survive the round-trip fee at these move sizes.
"""

from __future__ import annotations

import math

from strategy.base_strategy import BaseStrategy
from strategy.helpers import make_result, resolve_price, safe_dict
from strategy.geometry import fit_stop_to_target
from strategy.math_kernel import atr, closes, fee_floor, garch11_sigma, log_returns

WINDOW = 200


class BTCGARCHBreakout(BaseStrategy):

    name = "BTC GARCH Breakout"

    IMPULSE_BARS = 5
    SIGMA_K = 2.2
    MIN_PERSISTENCE = 0.90
    ALPHA = 0.10
    BETA = 0.85
    STOP_K = 2.0
    TP_K = 5.0                 # reward must beat the round trip, not tie it
    FEE_MULT = 8.0
    RR_TARGET = 2.0            # filter floor; stop derived from the target

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        values = closes(candles, WINDOW)
        if len(values) < self.IMPULSE_BARS + 40:
            return make_result(self.name, reason="Not enough history")

        returns = log_returns(values)
        sigma, persistence = garch11_sigma(
            returns, alpha=self.ALPHA, beta=self.BETA
        )
        if not sigma or sigma <= 0:
            return make_result(self.name, reason="GARCH sigma unavailable")

        reference = values[-(self.IMPULSE_BARS + 1)]
        if reference <= 0:
            return make_result(self.name, reason="Bad reference price")

        move = math.log(price / reference)
        threshold = self.SIGMA_K * sigma * math.sqrt(self.IMPULSE_BARS)

        if abs(move) < threshold:
            return make_result(
                self.name,
                reason=f"Impulse {abs(move)/sigma:.2f} sigma below {self.SIGMA_K}",
            )
        if persistence < self.MIN_PERSISTENCE:
            return make_result(
                self.name,
                side="BUY" if move > 0 else "SELL",
                reason=f"Volatility not clustering (persistence {persistence:.2f})",
            )

        atr_value = atr(candles)
        if not atr_value or atr_value <= 0:
            return make_result(self.name, reason="ATR unavailable")

        side = "BUY" if move > 0 else "SELL"
        sign = 1.0 if side == "BUY" else -1.0

        unit = max(atr_value, sigma * price * math.sqrt(self.IMPULSE_BARS))
        floor_distance = fee_floor(price, self.FEE_MULT)
        target_distance = max(self.TP_K * unit, floor_distance)
        stop_distance = fit_stop_to_target(
            price,
            target_distance,
            symbol=analysis.get("symbol"),
            rr=self.RR_TARGET,
        )
        if stop_distance is None:
            return make_result(
                self.name, reason="Stop too wide for one lot at this balance"
            )

        strength = abs(move) / max(sigma, 1e-9)
        confidence = 70.0 + min(18.0, (strength - self.SIGMA_K) * 4.0)
        if persistence >= 0.95:
            confidence += 4.0
        confidence = max(60.0, min(95.0, confidence))

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=(
                f"{strength:.1f}sigma impulse, persistence {persistence:.3f}"
            ),
            structural_sl=price - sign * stop_distance,
            structural_tp=price + sign * target_distance,
        )
