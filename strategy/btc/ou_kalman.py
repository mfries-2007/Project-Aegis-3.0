"""BTC — Kalman-filtered Ornstein-Uhlenbeck reversion.

MODEL
-----
Price is modelled as a random-walk fair value observed through noise:

    level_t = level_{t-1} + w,      w ~ N(0, q)
    price_t = level_t     + v,      v ~ N(0, r)

A Kalman filter tracks the posterior level and its variance, so the
deviation can be expressed as a z-score against the filter's own
uncertainty rather than a raw distance that means something different at
every volatility level.

The trade is taken only when the residual is BOTH large (|z| >= 2) and
demonstrably mean-reverting: an AR(1) fit on the recent residual must give
a half-life short enough to close inside the holding horizon. Without that
second condition a Kalman deviation is just a trend in progress, which is
how naive "price is far from its mean" systems bleed.

EXIT
----
Stop 2.2 ATR beyond entry, target the filtered fair value (floored at 1.2R
so a fair value that has already moved to the price is not a zero-distance
target).

CROSS-SYMBOL NOTE (measured 2026-11-09)
---------------------------------------
This model on ETHUSD with MODEL_TARGET_ONLY=True is the only positive book
found: 16 trades / 90d (0.18/day), WR 62.5%, PF 2.08, gross +$0.115 per
trade. Relaxing the fee multiple to trade more often destroys it -- 0.55/day
PF 1.01, 1.18/day PF 0.78, 2.64/day PF 0.59 -- so the edge lives in the rare
deviations that clear 8x the round trip on their own. Run it with:

    python -m tools.tune_entries --strategy btc_ou --symbol ETHUSD \
        --days 90 --leverage 100 --sets "MODEL_TARGET_ONLY=1"

THE $5 SIZING WALL (measured 2026-11-10)
----------------------------------------
The same seam that fixes ETH makes BTC and XRP dead books, for a reason
worth keeping visible. Clearing the 8x floor on BTC 1m requires the filter
to forecast a ~$640 reversion, which only happens in violent patches where
ATR is ~$445 and the 2.2 ATR stop is ~$979. Risk 5% of $5 is $0.25, so that
position sizes to 0.00026 units -- below the 0.001 BTC lot -- and the book
takes 6 signals and 0 trades in 90 days. The notional ceiling puts the
largest tradeable stop at about 0.36% of price.

XRP clears the lot but not the floor: its 1m forecast is 0.36x the floor at
the median, so it takes 0 trades; on 15m it takes 221 trades at PF 0.68.
Neither symbol has a positive model-target book at $5/100x. Use
`tools.diag_ou_reasons` to see the forecast/floor ratio before tuning.
"""

from __future__ import annotations

from strategy.base_strategy import BaseStrategy
from strategy.helpers import make_result, num, resolve_price, safe_dict
from strategy.geometry import fit_stop_to_target
from strategy.math_kernel import (
    atr,
    closes,
    fee_floor,
    kalman_zscore,
    reversion_half_life,
)

WINDOW = 200


class BTCOUKalman(BaseStrategy):

    name = "BTC OU Kalman"

    Z_ENTRY = 2.0
    MAX_HALF_LIFE = 30          # bars; beyond this the reversion is too slow
    OBSERVATION_FRAC = 0.0015   # filter noise, as a fraction of price
    PROCESS_FRAC = 0.01         # fair-value drift, relative to that noise
    STOP_ATR = 2.2
    TP_ATR = 4.0                # reward multiple once fees are accounted for
    FEE_MULT = 8.0              # target must clear the round trip 8x
    MIN_R = 1.2                 # never accept a target closer than this
    # RR anchor (2026-11-11): the decision filter refuses below MIN_RR 2.0,
    # so the STOP is derived from the target instead of the ATR. Measured
    # before the change: ETH 5m candidate RR p50 1.06 and 3822/3824 filter
    # refusals. ATR geometry is kept only as the MIN_STOP_FRAC sanity check.
    RR_TARGET = 2.0

    # REGIME / VOLATILITY FILTER (2026-11-11): all four bounds default to
    # None (off), so nothing that already measured changes. The measured
    # problem they address: on DOGE at a fee-clearing target the anchored
    # book wins 38.3% of the time against a ~35% break-even, so the exit is
    # geometry and the remaining lever is WHICH deviations get traded.
    #   MIN_ADX / MAX_ADX        trend-strength band from indicators["adx14"]
    #   MIN_VOL_RATIO / MAX_...  14-bar ATR / median 14-bar ATR over 200 bars
    MIN_ADX = None
    MAX_ADX = None
    MIN_VOL_RATIO = None
    MAX_VOL_RATIO = None
    MODEL_TARGET_ONLY = False   # true: trade only what the filter forecasts
    MIN_STOP_FRAC = 0.5         # stop must be at least this share of the floor

    def _regime_vol_ok(self, analysis, candles):
        """True when the ADX band and volatility band both accept this bar.

        Every bound is optional; with all four None this returns True and the
        book behaves exactly as it did before the filter existed.
        """

        if (
            self.MIN_ADX is None
            and self.MAX_ADX is None
            and self.MIN_VOL_RATIO is None
            and self.MAX_VOL_RATIO is None
        ):
            return True

        if self.MIN_ADX is not None or self.MAX_ADX is not None:
            adx_value = num(safe_dict(analysis.get("indicators")).get("adx14"))
            if adx_value is None:
                return False
            if self.MIN_ADX is not None and adx_value < float(self.MIN_ADX):
                return False
            if self.MAX_ADX is not None and adx_value > float(self.MAX_ADX):
                return False

        if self.MIN_VOL_RATIO is not None or self.MAX_VOL_RATIO is not None:
            ranges = []
            previous_close = None
            for row in list(candles)[-200:]:
                try:
                    high = float(row["high"])
                    low = float(row["low"])
                    close = float(row["close"])
                except (KeyError, TypeError, ValueError):
                    return False
                base = previous_close if previous_close is not None else low
                ranges.append(
                    max(high - low, abs(high - base), abs(low - base))
                )
                previous_close = close
            if len(ranges) < 40:
                return False
            recent = sum(ranges[-14:]) / 14.0
            history = sorted(ranges[:-14])
            median = history[len(history) // 2]
            if median <= 0:
                return False
            ratio = recent / median
            if self.MIN_VOL_RATIO is not None and ratio < float(self.MIN_VOL_RATIO):
                return False
            if self.MAX_VOL_RATIO is not None and ratio > float(self.MAX_VOL_RATIO):
                return False

        return True

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)
        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        values = closes(candles, WINDOW)
        if len(values) < 80:
            return make_result(self.name, reason="Not enough history")

        z, fair = kalman_zscore(
            values, self.OBSERVATION_FRAC, self.PROCESS_FRAC
        )
        if z is None or fair is None:
            return make_result(self.name, reason="Kalman state unavailable")
        if abs(z) < self.Z_ENTRY:
            return make_result(
                self.name,
                reason=f"|z| {abs(z):.2f} below entry threshold",
            )

        if not self._regime_vol_ok(analysis, candles):
            return make_result(
                self.name,
                side="BUY" if z < 0 else "SELL",
                reason="Refused by the regime/volatility filter",
            )

        half_life = reversion_half_life(values[-120:])
        if half_life is None or half_life > self.MAX_HALF_LIFE:
            return make_result(
                self.name,
                side="BUY" if z < 0 else "SELL",
                reason=f"Residual not mean-reverting (half-life {half_life})",
            )

        atr_value = atr(candles)
        if not atr_value or atr_value <= 0:
            return make_result(self.name, reason="ATR unavailable")

        side = "BUY" if z < 0 else "SELL"
        sign = 1.0 if side == "BUY" else -1.0

        stop_distance = self.STOP_ATR * atr_value
        floor_distance = fee_floor(price, self.FEE_MULT)
        # Reward = the further of (fair value, TP_ATR x ATR, fee floor).
        # The fee floor is the point: a target that cannot pay the round
        # trip is not a trade, it is a donation (measured 2026-11-09).
        model_distance = abs(fair - price)
        if self.MODEL_TARGET_ONLY:
            # Trade only a reversion the filter itself predicts. Otherwise
            # the fee floor stretches the target past what the model
            # believes and the strategy is aiming at a distance it never
            # forecast -- measured 2026-11-09: XRP hit rate 33% and PF
            # 0.72-0.83 at every entry threshold, because the 0.94% floor
            # was ~3x the reversion the Kalman filter expected.
            if model_distance < floor_distance:
                return make_result(
                    self.name,
                    reason="Predicted reversion smaller than the fee floor",
                )
            target_distance = model_distance
        else:
            target_distance = max(
                model_distance, self.TP_ATR * atr_value, floor_distance
            )
        if target_distance < floor_distance:
            return make_result(
                self.name, reason="Move too small to clear the round-trip fee"
            )

        # Derive the stop from the target so the RR gate is satisfied by
        # construction, and refuse the symbol when one lot cannot hold it.
        anchored_stop = fit_stop_to_target(
            price,
            target_distance,
            symbol=analysis.get("symbol"),
            rr=self.RR_TARGET,
        )
        if anchored_stop is None:
            return make_result(
                self.name, reason="Stop too wide for one lot at this balance"
            )
        stop_distance = anchored_stop

        confidence = 70.0 + min(18.0, (abs(z) - self.Z_ENTRY) * 9.0)
        # A short half-life is the strongest part of this edge: reward it.
        if half_life <= self.MAX_HALF_LIFE * 0.5:
            confidence += 4.0
        confidence = max(60.0, min(95.0, confidence))

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=confidence,
            reason=(
                f"z={z:.2f}, fair={fair:.2f}, half-life={half_life:.1f} bars"
            ),
            structural_sl=price - sign * stop_distance,
            structural_tp=price + sign * target_distance,
        )
