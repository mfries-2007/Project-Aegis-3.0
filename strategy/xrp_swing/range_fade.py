"""XRP SWING — Range Fade Reversion (strategy 2 of 2).

THESIS
------
The companion to VWAP Stretch, firing on different evidence: price
closes *through* a Bollinger band while RSI sits at an extreme and the
tape is flat. A VWAP stretch is a slow drift away from the mean; a band
breach is a fast flush — the kind of 1-2 bar overshoot that snaps back
hardest. Two shapes, one thesis, so the book has something to do in both.

GEOMETRY
--------
Identical arithmetic to the VWAP strategy and deliberately so: 0.60%
target, 1.60% stop — a 2.67:1 stop:target ratio, which is the shape
that measured 86% on the six-day window (see vwap_stretch's docstring
for the full sweep). Sharing the geometry is what lets the two
strategies be compared as ONE book rather than argued about per-cell —
the only difference between them is the evidence that admits a trade.

The band breach is measured in ATR so the rule means the same thing in a
quiet week and a fast one.
"""

from filters.xrp_swing.admission import (
    MAX_LEVERAGE,
    TICK_SIZE,
    admit,
    round_to_tick,
)
from filters.xrp_swing import knobs
from filters.xrp_swing.regime import regime_ok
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


class XRPSwingRangeReversion(BaseStrategy):

    name = "Swing Range Reversion"

    # How far beyond the band the close must sit, in ATR.
    MIN_BREACH_ATR = 0.10

    # Flat tape only: a band breach inside a trend is a continuation.
    MAX_ADX = 22.0

    RSI_BUY_MAX = 32.0
    RSI_SELL_MIN = 68.0

    TP_PCT = 0.0060
    SL_PCT = 0.0160

    # Same per-round override contract as the VWAP strategy (see that
    # file): the stop is what decides this book, so a round must be able
    # to vary it without editing code.
    TP_ENV = "AEGIS_XRP_SWING_TP_PCT"
    SL_ENV = "AEGIS_XRP_SWING_SL_PCT"
    LEV_ENV = "AEGIS_XRP_SWING_GUARD_LEVERAGE"

    def _pct(self, name, default):
        import os

        raw = os.environ.get(name, "").strip()
        if not raw:
            return default
        try:
            value = float(raw)
        except ValueError:
            return default
        return value if value > 0 else default

    def geometry(self):
        return (
            self._pct(self.TP_ENV, self.TP_PCT),
            self._pct(self.SL_ENV, self.SL_PCT),
            self._pct(self.LEV_ENV, MAX_LEVERAGE),
        )

    def evaluate(self, analysis):

        analysis = safe_dict(analysis)

        mode = upper(analysis.get("trade_mode"))
        if mode and mode not in ("SWING",):
            return make_result(self.name, reason="SWING only")

        price = resolve_price(analysis)
        if price is None or price <= 0:
            return make_result(self.name, reason="No price")

        indicators = safe_dict(analysis.get("indicators"))
        bands = safe_dict(indicators.get("bollinger"))
        atr = num(indicators.get("atr14"))
        rsi = num(indicators.get("rsi14"))
        adx = num(indicators.get("adx14"))

        if atr is None or atr <= 0 or rsi is None:
            return make_result(self.name, reason="Missing ATR/RSI")

        # NOTE: these locals are deliberately not named `upper`/`lower` --
        # `upper` is the imported string helper this module calls above,
        # and rebinding it raised UnboundLocalError on the first bar
        # (measured 2026-11-03).
        lower_band = num(bands.get("lower"))
        upper_band = num(bands.get("upper"))
        middle = num(bands.get("middle"))
        if lower_band is None or upper_band is None:
            return make_result(self.name, reason="Missing Bollinger bands")

        # --- volatility regime (2026-11-03) ---------------------------
        # A band breach in a compressed band and one in an expanded band
        # are different trades; ADX cannot separate them. Off unless
        # AEGIS_XRP_SWING_REGIMES names the regimes to keep.
        _bw_rank = num(bands.get("width_pct_rank"))
        _regime_allowed, _regime, _regime_reason = regime_ok(_bw_rank)
        if not _regime_allowed:
            return make_result(self.name, reason=_regime_reason)

        # Selectivity dials, per round (filters/xrp_swing/knobs.py):
        # unset or unparseable means the strategy constant.
        _min_breach = knobs.number(knobs.MIN_BREACH_ENV, self.MIN_BREACH_ATR)
        _max_adx = knobs.number(knobs.MAX_ADX_ENV, self.MAX_ADX)
        _rsi_buy = knobs.number(knobs.RSI_BUY_ENV, self.RSI_BUY_MAX)
        _rsi_sell = knobs.number(knobs.RSI_SELL_ENV, self.RSI_SELL_MIN)

        # Signed distance beyond a band, in ATR. Positive = beyond it.
        below_atr = (lower_band - price) / atr
        above_atr = (price - upper_band) / atr

        if below_atr >= _min_breach:
            side = "BUY"
            breach_atr = below_atr
        elif above_atr >= _min_breach:
            side = "SELL"
            breach_atr = above_atr
        else:
            return make_result(
                self.name,
                reason=(
                    f"No band breach (below {below_atr:.2f}, "
                    f"above {above_atr:.2f} ATR)"
                ),
            )

        if side == "BUY" and rsi > _rsi_buy:
            return make_result(
                self.name, side=side, reason="RSI does not confirm exhaustion",
            )
        if side == "SELL" and rsi < _rsi_sell:
            return make_result(
                self.name, side=side, reason="RSI does not confirm exhaustion",
            )

        tp_pct, sl_pct, guard_leverage = self.geometry()
        if side == "BUY":
            stop_loss = price * (1.0 - sl_pct)
            take_profit = price * (1.0 + tp_pct)
        else:
            stop_loss = price * (1.0 + sl_pct)
            take_profit = price * (1.0 - tp_pct)

        stop_loss = round_to_tick(stop_loss, TICK_SIZE)
        take_profit = round_to_tick(take_profit, TICK_SIZE)

        # The band middle is the natural mean; report the distance to it so
        # a runner can see whether the target sits before or after it.
        stretch_atr = None
        if middle:
            stretch_atr = abs(float(middle) - price) / atr

        allowed, reasons = admit(
            side,
            price,
            take_profit,
            stop_loss,
            leverage=guard_leverage,
            adx=adx,
            max_adx=_max_adx,
            stretch_atr=None,          # a breach, not a stretch, admits this
            min_stretch_atr=None,
        )
        if not allowed:
            return make_result(
                self.name, side=side, confidence=0, reason="; ".join(reasons),
            )

        score = ConfidenceScore(55, "band_breach")
        detail = [f"{breach_atr:.2f} ATR beyond band"]

        if breach_atr >= 0.5:
            score.add(15, "hard_breach")
            detail.append("hard breach (>= 0.5 ATR)")
        elif breach_atr >= 0.25:
            score.add(8, "clear_breach")

        if side == "BUY" and rsi <= 25:
            score.add(15, "rsi_oversold")
            detail.append("RSI oversold")
        elif side == "SELL" and rsi >= 75:
            score.add(15, "rsi_overbought")
            detail.append("RSI overbought")

        if adx is not None and float(adx) <= 18:
            score.add(8, "flat_tape")
            detail.append(f"flat tape (ADX {float(adx):.0f})")

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=clamp(score.total),
            reason="; ".join(detail),
            structural_sl=stop_loss,
            structural_tp=take_profit,
            **score.as_extra(),
        )
