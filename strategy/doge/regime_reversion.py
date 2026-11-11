"""DOGE — the pooled regime-scored reversion book. ONE rule, one book.

THE RULE, IN ONE SENTENCE
-------------------------
Buy or sell DOGE against a Kalman fair-value deviation of at least Z_ENTRY
sigma, but only when the continuous chop x volatility score is at or above
SCORE_MIN, and always with a fee-clearing target and the stop derived from it
at RR 2.

WHY ONE BOOK INSTEAD OF ANOTHER CELL (measured 2026-11-11)
----------------------------------------------------------
Fifteen separate mechanism/symbol/settings cells were measured on DOGE and
every one that looked positive was 2-50 trades. A +0.2R edge with a 1.9R
standard deviation needs roughly 300 outcomes before a 95% interval excludes
zero, so fifteen 18-trade cells cannot settle anything -- and the one that
looked best (MAX_ADX=20 + VOL>=1.5: 18 trades, 50% WR, PF 1.40) halved when
its ADX cut moved two points, and fell to PF 0.39 on DOGE 1m.

So this is deliberately NOT another threshold cell. It is the same idea made
continuous (strategy.regime.regime_score) and pooled into a single rule with a
single trade stream, so the sample grows in one place instead of fragmenting.

ENTRY
-----
    z        = Kalman residual in the filter's own sigma units
    |z|      >= Z_ENTRY                       (the deviation is unusual)
    half-life <= MAX_HALF_LIFE                (it demonstrably reverts)
    score    >= SCORE_MIN                     (chop x volatility, continuous)

EXIT
----
    target = max(TP_ATR * ATR, fee_mult * round_trip * price)
    stop   = target / RR_TARGET

which is `strategy.geometry`, so the target always clears the 0.944% fee wall,
the RR is exactly 2.0 for the decision filter, and the symbol is refused
outright when one lot cannot hold the stop.

MEASURED (2026-11-11): NO EDGE -- DO NOT ENABLE
-----------------------------------------------
DOGEUSD, 90 days, $5 at 100x, 5m bars, one pooled trade stream:

    SCORE_MIN  trades  /day   WR     net      PF    first half  second half
    0.6         362    4.05  37.0%  -6.407   0.89   -9.301      +2.893
    0.7         288    3.22  35.1%  -8.825   0.81   -8.351      -0.474
    0.8         231    2.59  33.8%  -8.531   0.76   -9.475      +0.944
    0.9         164    1.84  31.7%  -8.743   0.67   -6.976      -1.768
    1.0         125    1.40  28.8%  -9.045   0.56   -6.155      -2.890

Pooling did exactly what pooling is for: it turned a knife-edge 18-trade cell
into 125-362 trades, and the edge vanished as the sample grew. The best
threshold (0.60) is still PF 0.89 and positive only in the second half, so the
earlier 50% win-rate cell at n=18 was noise rather than an edge.

The continuous score does not rescue the mechanism. Kept for the record; not
in the roster.
"""

from __future__ import annotations

from strategy.base_strategy import BaseStrategy
from strategy.geometry import fit_stop_to_target
from strategy.helpers import make_result, resolve_price, safe_dict
from strategy.math_kernel import (
    atr,
    closes,
    fee_floor,
    kalman_zscore,
    reversion_half_life,
)
from strategy.regime import regime_score


class DOGERegimeReversion(BaseStrategy):

    name = "DOGE Regime Reversion"

    # --- entry -----------------------------------------------------
    Z_ENTRY = 2.0
    MAX_HALF_LIFE = 30
    SCORE_MIN = 0.80
    OBSERVATION_FRAC = 0.0015
    PROCESS_FRAC = 0.008

    # --- exit ------------------------------------------------------
    TP_ATR = 5.0
    FEE_MULT = 8.0
    RR_TARGET = 2.0

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        values = closes(candles, 200)
        if len(values) < 80:
            return make_result(self.name, reason="Not enough history")

        z, _fair = kalman_zscore(
            values, self.OBSERVATION_FRAC, self.PROCESS_FRAC
        )
        if z is None:
            return make_result(self.name, reason="Kalman state unavailable")
        if abs(z) < self.Z_ENTRY:
            return make_result(
                self.name, reason=f"|z| {abs(z):.2f} below entry threshold"
            )

        half_life = reversion_half_life(values[-120:])
        if half_life is None or half_life > self.MAX_HALF_LIFE:
            return make_result(
                self.name,
                side="BUY" if z < 0 else "SELL",
                reason=f"Residual not mean-reverting (half-life {half_life})",
            )

        measured = regime_score(analysis)
        if measured is None:
            # A missing ADX or range series is not evidence of chop.
            return make_result(self.name, reason="Regime score unavailable")
        score, adx, ratio = measured
        if score < self.SCORE_MIN:
            return make_result(
                self.name,
                reason=(
                    f"Regime score {score:.2f} below {self.SCORE_MIN} "
                    f"(adx {adx:.0f}, vol {ratio:.2f})"
                ),
            )

        atr_value = atr(candles)
        if not atr_value or atr_value <= 0:
            return make_result(self.name, reason="ATR unavailable")

        target_distance = max(
            self.TP_ATR * atr_value, fee_floor(price, self.FEE_MULT)
        )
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

        side = "BUY" if z < 0 else "SELL"
        sign = 1.0 if side == "BUY" else -1.0

        confidence = 70.0 + min(18.0, (abs(z) - self.Z_ENTRY) * 9.0)
        if half_life <= self.MAX_HALF_LIFE * 0.5:
            confidence += 4.0
        confidence = max(60.0, min(95.0, confidence))

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=(
                f"z={z:.2f}, half-life={half_life:.1f}, score {score:.2f} "
                f"(adx {adx:.0f}, vol {ratio:.2f})"
            ),
            structural_sl=price - sign * stop_distance,
            structural_tp=price + sign * target_distance,
        )
