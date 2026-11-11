"""ETH — Hawkes self-exciting burst.

MODEL
-----
Momentum has a mechanism only when order flow is self-exciting: a large
move raises the probability of the next large move. A Hawkes process
models exactly that intensity:

    lambda(t) = mu + sum_i alpha * exp(-beta * (t - t_i))

over the event times t_i (bars whose return exceeded a sigma threshold).
The branching ratio lambda/mu > 1 is the measurable statement "moves are
clustering right now". When it is high AND the latest bar is itself an
impulse, continuation is the model's prediction.

EXIT
----
Stop 1.8 ATR, target 3.2 ATR. The wider stop is deliberate: this strategy
enters INTO a fast move, so a stop inside the burst's own noise band is
donated to the exchange.
"""

from __future__ import annotations

import math

from strategy.base_strategy import BaseStrategy
from strategy.helpers import make_result, resolve_price, safe_dict
from strategy.geometry import fit_stop_to_target
from strategy.math_kernel import (
    atr,
    closes,
    fee_floor,
    hawkes_intensity_ratio,
    log_returns,
    resample,
)

# Measured 2026-11-09: on 1m ETH candles a fee-clearing 5-ATR target needs an
# ATR of 0.19% while the median 1m ATR is 0.06%, so the book fired 0.07
# trades/day. On 5m candles the median ATR is 0.147% and 63% of bars clear a
# 5x fee floor, which is what lets the same model trade daily.
WINDOW = 40                 # 5m bars (40 x 5 = 200 one-minute bars)


class ETHHawkesBurst(BaseStrategy):

    name = "ETH Hawkes Burst"

    BAR_GROUP = 5              # aggregate 1m -> 5m inside evaluate()
    RATIO_ENTRY = 1.50         # measured: 1.20-1.30 trade daily but lose money;
                               # 1.50 is the first band with PF > 3
    IMPULSE_SIGMA = 0.70       # was 0.9
    DECAY = 0.85
    STOP_ATR = 2.0
    TP_ATR = 5.0               # was 3.2: the only book that survived did so
    FEE_MULT = 5.0             # 0.59% target; 5 ATR of 5m ETH is 0.74%
    RR_TARGET = 2.0            # filter floor; stop derived from the target

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        series = resample(candles, self.BAR_GROUP)
        values = closes(series, WINDOW)
        if len(values) < 30:
            return make_result(self.name, reason="Not enough history")

        returns = log_returns(values)
        ratio = hawkes_intensity_ratio(
            returns, impulse_sigma=self.IMPULSE_SIGMA, decay=self.DECAY
        )
        if ratio is None:
            return make_result(self.name, reason="No impulse events to cluster")

        if ratio < self.RATIO_ENTRY:
            return make_result(
                self.name,
                reason=f"Clustering ratio {ratio:.2f} below {self.RATIO_ENTRY}",
            )

        sigma = math.sqrt(sum(r * r for r in returns) / len(returns))
        if sigma <= 0:
            return make_result(self.name, reason="Zero sigma")

        # The impulse may be either of the last two bars. The intensity
        # ratio peaks on the bar AFTER the event, so requiring the FINAL
        # bar itself to be the impulse discarded exactly the signal the
        # ratio had just detected (measured 2026-11-09: 0 valid signals in
        # 4,800 ETH bars).
        recent = returns[-2:]
        last = max(recent, key=abs)
        if abs(last) < self.IMPULSE_SIGMA * sigma:
            return make_result(
                self.name,
                reason="No impulse in the last two bars",
            )

        atr_value = atr(series)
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

        side = "BUY" if last > 0 else "SELL"
        sign = 1.0 if side == "BUY" else -1.0

        confidence = 70.0 + min(18.0, (ratio - self.RATIO_ENTRY) * 10.0)
        confidence = max(60.0, min(95.0, confidence))

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=f"Hawkes ratio {ratio:.2f}, last {last/sigma:.1f} sigma",
            structural_sl=price - sign * stop_distance,
            structural_tp=price + sign * target_distance,
        )
