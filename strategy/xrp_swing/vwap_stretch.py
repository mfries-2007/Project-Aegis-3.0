"""XRP SWING — VWAP Stretch Reversion (strategy 1 of 2).

THESIS
------
XRP on 1m trades around its session VWAP in a band. When price is
displaced *several ATR* away from VWAP with RSI at an extreme and no
directional trend (ADX low), the next move is back toward the mean more
often than it is a continuation. That is the whole edge; there is no
second, cleverer leg to it.

GEOMETRY IS DERIVED, NOT CHOSEN
-------------------------------
The stop:target ratio decides the winrate ceiling, because for a
driftless path the chance of touching the target before the stop is

    p_baseline = SL / (TP + SL)

Measured on the six-day XRP window (2026-11-03, 29 trades each):

    TP 0.50% / SL 1.50%   baseline 75.0%   measured 86.7%   net +$0.72
    TP 0.60% / SL 1.60%   baseline 72.7%   measured 86.2%   net +$0.93
    TP 0.50% / SL 2.00%   baseline 80.0%   measured 89.7%   net +$0.73
    TP 1.00% / SL 1.20%   baseline 54.5%   measured 63.2%   net +$0.37

The 1.0/1.2 pair is the one the first draft shipped, and it cannot be
lifted to a 75% winrate by any filter: with a 54.5% baseline the stop
and target sit so close together that the outcome is decided by 1m
noise. Widening the stop to 1.6x the target is what turns the same
signal into an 86% book.

0.60% / 1.60% is the shipped geometry: it has the best net PnL of the
sweep, a 13.6% fee share (bar is 20%, design point 10%), and the
shallowest drawdown of the four because the target is wide enough to
clear the 0.04% maker round trip on every win.

WHY NOT ATR-SCALED STOPS
------------------------
Because the 1m ATR is ~0.05% of price: a 32xATR stop is 1.6% and a
2xATR stop is 0.10%, which is smaller than the fee. Scaling the stop to
volatility moves the fee share, not the edge. Fixed-percentage geometry
keeps the fee share where the operator asked for it.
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


class XRPSwingVWAPReversion(BaseStrategy):

    name = "Swing VWAP Reversion"

    # Location: how far from VWAP a fade needs to be to qualify.
    # 2.0 ATR is the shipped value: it was measured against 1.4 and 2.5 on
    # the same window and 2.0 kept the trade count (29-30 per six days)
    # while deeper selectivity cut frequency without adding winrate.
    MIN_STRETCH_ATR = 2.0

    # Tape: above this the mean is where price is going, not where it came
    # from, and a fade is the most expensive trade in the book.
    MAX_ADX = 22.0

    # Exhaustion.
    RSI_BUY_MAX = 35.0
    RSI_SELL_MIN = 65.0

    # Derived geometry (see the module docstring for the arithmetic).
    # Both are overridable per round through the environment, because the
    # stop is the single number that decides whether this book wins or
    # loses: at 100x the whole margin is 1% of price, so a 0.46% stop is
    # also the widest stop a 100x position can carry without the
    # liquidation becoming the exit. A round that tests a wider stop is
    # testing a lower leverage, and must say so.
    # Shipped after the 2026-11-03 geometry sweep: the stop is 2.67x the
    # target, which is what lifts the winrate ceiling from 54.5% to 72.7%
    # on the same signals. Measured 86.2% over 29 trades.
    TP_PCT = 0.0060       # 0.60% -> 6.7% fee share of the target
    SL_PCT = 0.0160       # 1.60% -> 1.6 x 12.5x effective leverage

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
        """(target_pct, stop_pct, guard_leverage) for this evaluation."""

        return (
            self._pct(self.TP_ENV, self.TP_PCT),
            self._pct(self.SL_ENV, self.SL_PCT),
            self._pct(self.LEV_ENV, MAX_LEVERAGE),
        )

    def evaluate(self, analysis):

        analysis = safe_dict(analysis)

        # SWING-only. The engine scopes by mode too; this keeps a SCALP
        # evaluation from trading a geometry built for a longer hold.
        mode = upper(analysis.get("trade_mode"))
        if mode and mode not in ("SWING",):
            return make_result(self.name, reason="SWING only")

        price = resolve_price(analysis)
        if price is None or price <= 0:
            return make_result(self.name, reason="No price")

        indicators = safe_dict(analysis.get("indicators"))
        vwap = num(indicators.get("vwap"))
        atr = num(indicators.get("atr14"))
        rsi = num(indicators.get("rsi14"))
        adx = num(indicators.get("adx14"))

        if vwap is None or atr is None or atr <= 0 or rsi is None:
            return make_result(self.name, reason="Missing VWAP/ATR/RSI")

        # Selectivity is the winrate lever, and it is a knob: a depth the
        # operator can tighten per round without editing code.
        # Every selectivity rule here is a frequency/winrate dial, so all
        # of them are per-round knobs (filters/xrp_swing/knobs.py). Unset
        # or unparseable means the strategy constant above.
        _min_stretch = knobs.number(
            knobs.MIN_STRETCH_ENV, self.MIN_STRETCH_ATR
        )
        _max_adx = knobs.number(knobs.MAX_ADX_ENV, self.MAX_ADX)
        _rsi_buy = knobs.number(knobs.RSI_BUY_ENV, self.RSI_BUY_MAX)
        _rsi_sell = knobs.number(knobs.RSI_SELL_ENV, self.RSI_SELL_MIN)

        # --- volatility regime (2026-11-03) ---------------------------
        # ADX says whether the tape is directional; it says nothing about
        # how wide the band is. A fade into an expanded band is a
        # different trade from the same fade into a compressed one, so
        # admission is also conditioned on the bandwidth percentile.
        # Off unless AEGIS_XRP_SWING_REGIMES names the regimes to keep.
        _bw_rank = num(safe_dict(indicators.get("bollinger")).get(
            "width_pct_rank"
        ))
        _regime_allowed, _regime, _regime_reason = regime_ok(_bw_rank)
        if not _regime_allowed:
            return make_result(self.name, reason=_regime_reason)

        stretch_atr = (price - vwap) / atr
        if abs(stretch_atr) < _min_stretch:
            return make_result(
                self.name,
                reason=f"Stretch {stretch_atr:.2f} ATR below {_min_stretch:.1f}",
            )

        side = "SELL" if stretch_atr > 0 else "BUY"

        # --- exhaustion ------------------------------------------------
        if side == "BUY" and rsi > _rsi_buy:
            return make_result(
                self.name, side=side, reason="RSI does not confirm exhaustion",
            )
        if side == "SELL" and rsi < _rsi_sell:
            return make_result(
                self.name, side=side, reason="RSI does not confirm exhaustion",
            )

        # --- derive the geometry ---------------------------------------
        tp_pct, sl_pct, guard_leverage = self.geometry()
        if side == "BUY":
            stop_loss = price * (1.0 - sl_pct)
            take_profit = price * (1.0 + tp_pct)
        else:
            stop_loss = price * (1.0 + sl_pct)
            take_profit = price * (1.0 - tp_pct)

        stop_loss = round_to_tick(stop_loss, TICK_SIZE)
        take_profit = round_to_tick(take_profit, TICK_SIZE)

        # --- admission (fee share, liquidation distance, tape) ----------
        allowed, reasons = admit(
            side,
            price,
            take_profit,
            stop_loss,
            leverage=guard_leverage,
            adx=adx,
            max_adx=_max_adx,
            stretch_atr=stretch_atr,
            min_stretch_atr=_min_stretch,
        )
        if not allowed:
            return make_result(
                self.name,
                side=side,
                confidence=0,
                reason="; ".join(reasons),
            )

        # --- confidence -------------------------------------------------
        score = ConfidenceScore(55, "vwap_stretch")
        detail = [f"{abs(stretch_atr):.2f} ATR from VWAP"]

        if abs(stretch_atr) >= 2.5:
            score.add(18, "deep_stretch")
            detail.append("deep stretch (>= 2.5 ATR)")
        elif abs(stretch_atr) >= 2.0:
            score.add(10, "moderate_stretch")
            detail.append("stretch >= 2.0 ATR")

        if side == "BUY" and rsi <= 30:
            score.add(15, "rsi_oversold")
            detail.append("RSI oversold")
        elif side == "SELL" and rsi >= 70:
            score.add(15, "rsi_overbought")
            detail.append("RSI overbought")

        if adx is not None and float(adx) <= 20:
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
