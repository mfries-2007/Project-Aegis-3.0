"""ETH — Lo-MacKinlay variance-ratio regime switch.

MODEL
-----
The variance ratio compares the variance of q-bar returns to q times the
variance of 1-bar returns:

    VR(q) = Var(r_q) / (q * Var(r_1))

It is a direct test of the random-walk null:
    VR > 1  -> positive autocorrelation, moves persist  -> trade with them
    VR < 1  -> negative autocorrelation, moves reverse  -> fade them
    VR ~ 1  -> no exploitable serial structure          -> stand aside

This is deliberately one strategy with two behaviours: the regime decides
which one is active, rather than a momentum system and a reversion system
fighting over the same candles with no test of which regime we are in.

EXIT
----
Symmetric volatility geometry: stop 2.2 ATR, target 2.5 ATR.
"""

from __future__ import annotations

from strategy.base_strategy import BaseStrategy
from strategy.helpers import make_result, resolve_price, safe_dict
from strategy.geometry import fit_stop_to_target
from strategy.math_kernel import atr, closes, fee_floor, variance_ratio

WINDOW = 200


class ETHVarianceRatio(BaseStrategy):

    name = "ETH Variance Ratio"

    Q = 8
    TREND_ABOVE = 1.80         # measured: 1.50 traded 3.04/d at PF 0.579;
    REVERT_BELOW = 0.45        # 1.80/0.45 traded 1.81/d at PF 0.813
    STOP_ATR = 2.0
    TP_ATR = 5.0
    FEE_MULT = 8.0
    RR_TARGET = 2.0            # filter floor; stop derived from the target

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        values = closes(candles, WINDOW)
        if len(values) < self.Q * 8:
            return make_result(self.name, reason="Not enough history")

        ratio = variance_ratio(values, self.Q)
        if ratio is None:
            return make_result(self.name, reason="Variance ratio unavailable")

        reference = values[-(self.Q + 1)]
        if reference <= 0:
            return make_result(self.name, reason="Bad reference price")
        drift = price / reference - 1.0
        if drift == 0:
            return make_result(self.name, reason="No q-bar drift")

        direction = 1.0 if drift > 0 else -1.0

        if ratio >= self.TREND_ABOVE:
            sign = direction            # momentum: follow the drift
            regime = "trending"
        elif ratio <= self.REVERT_BELOW:
            sign = -direction           # mean reversion: fade the drift
            regime = "mean-reverting"
        else:
            return make_result(
                self.name,
                reason=f"VR {ratio:.2f} is random-walk, no edge",
            )

        atr_value = atr(candles)
        if not atr_value or atr_value <= 0:
            return make_result(self.name, reason="ATR unavailable")

        floor_distance = fee_floor(price, self.FEE_MULT)
        target_distance = max(self.TP_ATR * atr_value, floor_distance)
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

        side = "BUY" if sign > 0 else "SELL"

        # The further VR sits from 1, the stronger the serial structure.
        extremity = abs(ratio - 1.0)
        confidence = 70.0 + min(18.0, extremity * 40.0)
        confidence = max(60.0, min(95.0, confidence))

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=f"VR({self.Q})={ratio:.2f} ({regime}), drift {drift*100:.2f}%",
            structural_sl=price - sign * stop_distance,
            structural_tp=price + sign * target_distance,
        )
