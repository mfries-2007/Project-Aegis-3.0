"""XRP MICRO -- Micro Reversion (2026-11-04). One symbol, one mode.

WHY THIS EXISTS
---------------
The swing book earns +0.0578% of notional per trade and takes ~106 trades
a year. A $1 account cannot compound its way to anything on that: the
arithmetic says ~10%/yr at a survivable size. Frequency is the only lever
left, and frequency on a 1h book does not exist -- so this is a different
book, on 1m/5m, for XRPUSD only, in MICRO mode only.

THE THESIS
----------
On a minute chart, a deviation from the mean is mostly microstructure
noise: one seller clips the book, price gaps below the EMA, and the same
liquidity refills it. That bounce is real but small, which is exactly why
it needs a *sample rate* the swing book cannot reach.

The trade is: a flush to a fresh short-term extreme, stretched from the
EMA by a volatility-scaled distance, at an RSI(2) extreme, in a tape that
is not trending and not panicking. Target a fraction of ATR, stop a
multiple of the target.

THE THREE THINGS THAT KILL IT, ALL AS FILTERS
---------------------------------------------
1. **Cost.** 0.0525% round trip. A target under 4x cost is refused in
   ``admission`` -- not because the signal is bad, because the win cannot
   pay the fee.
2. **Panic.** Reversion works while deviations are noise. Above the 90th
   volatility percentile they are information, and the stretch continues.
3. **Trend.** ADX above the ceiling means the "flush" is a continuation.
   Fading it is donating to the trend.

Entry is evaluated on the CLOSE of a bar; the fill is the next bar's
open. That is slower than reality by one bar and it is the conservative
direction.
"""

import os

from filters.xrp_micro import knobs
from filters.xrp_micro.admission import (
    LOT_SIZE,
    MAX_LEVERAGE,
    admit,
    geometry_from_atr,
    round_to_tick,
    TICK_SIZE,
)
from filters.xrp_micro.regime import flat_enough, regime_ok, session_ok
from strategy.base_strategy import BaseStrategy
from strategy.confidence_score import ConfidenceScore
from strategy.helpers import clamp, make_result, num, resolve_price, safe_dict, upper


class XRPMicroReversion(BaseStrategy):

    name = "Micro Reversion"

    # Symbol and mode lock. The book is not a general-purpose strategy:
    # the thresholds below were measured on XRP's 1m/5m tape and mean
    # something different on a 0.6%-ATR symbol or a 1h chart.
    SYMBOL = "XRPUSD"
    MODE = "MICRO"

    # Stretch from the EMA, in ATR. 1.2 is a real flush, not noise.
    MIN_STRETCH_ATR = 1.2

    # RSI(2): the shortest exhaustion read that still means anything.
    RSI_BUY_MAX = 10.0
    RSI_SELL_MIN = 90.0

    # Geometry as ATR multiples. 0.5 / 1.5 is the 1:3 shape the swing book
    # uses, expressed in volatility instead of fixed percent -- so the
    # book is the same bet in a quiet hour and a fast one.
    TP_ATR = 0.5
    SL_ATR = 1.5

    # Bars to wait after an exit before another entry, so one flush is
    # not counted four times.
    COOLDOWN_BARS = 5

    def _regimes(self):
        """Regimes allowed this round, from ``AEGIS_XRP_MICRO_REGIMES``.

        Unset means the two states the thesis claims: a normal tape and
        a normal expansion. ``all`` is for measurement, not for live use.
        """

        raw = str(os.environ.get(knobs.REGIMES_ENV, "") or "").strip()
        if not raw:
            return ("EXPANDED", "NORMAL")
        if raw.lower() == "all":
            return ("EXPANDED", "NORMAL", "COMPRESSED", "PANIC")
        named = tuple(part.strip().upper() for part in raw.split(",") if part.strip())
        return named or ("EXPANDED", "NORMAL")

    def _settings(self):
        return {
            "min_stretch": knobs.number(knobs.STRETCH_ENV, self.MIN_STRETCH_ATR),
            "rsi_buy": knobs.number(knobs.RSI_BUY_ENV, self.RSI_BUY_MAX),
            "rsi_sell": knobs.number(knobs.RSI_SELL_ENV, self.RSI_SELL_MIN),
            "tp_atr": knobs.number(knobs.TP_ATR_ENV, self.TP_ATR),
            "sl_atr": knobs.number(knobs.SL_ATR_ENV, self.SL_ATR),
            "cooldown": knobs.number(knobs.COOLDOWN_ENV, self.COOLDOWN_BARS),
            "risk_pct": knobs.number(knobs.RISK_ENV, 0.02),
        }

    def evaluate(self, analysis):

        analysis = safe_dict(analysis)

        symbol = upper(analysis.get("symbol"))
        if symbol and symbol != self.SYMBOL:
            return make_result(self.name, reason=f"{self.SYMBOL} only")

        mode = upper(analysis.get("trade_mode"))
        if mode and mode != self.MODE:
            return make_result(self.name, reason="MICRO only")

        price = resolve_price(analysis)
        if price is None or price <= 0:
            return make_result(self.name, reason="No price")

        indicators = safe_dict(analysis.get("indicators"))
        ema = num(indicators.get("ema20"))
        atr = num(indicators.get("atr14"))
        rsi = num(indicators.get("rsi2"))
        adx = num(indicators.get("adx14"))
        atr_pct = num(indicators.get("atr_pct"))
        atr_rank = num(indicators.get("atr_pct_rank"))
        low_10 = num(indicators.get("low_10"))
        high_10 = num(indicators.get("high_10"))

        if ema is None or atr is None or atr <= 0 or rsi is None:
            return make_result(self.name, reason="Missing EMA/ATR/RSI")
        if atr_pct is None:
            atr_pct = atr / price

        settings = self._settings()

        # --- cooldown -------------------------------------------------
        since_exit = num(analysis.get("bars_since_exit"))
        if since_exit is not None and since_exit < settings["cooldown"]:
            return make_result(
                self.name, reason=f"cooldown ({since_exit:.0f} bars since exit)"
            )

        # --- session --------------------------------------------------
        start = knobs.number(knobs.SESSION_START_ENV, 0.0)
        end = knobs.number(knobs.SESSION_END_ENV, 24.0)
        if not session_ok(analysis.get("time"), start, end):
            return make_result(self.name, reason="outside session window")

        # --- regime ---------------------------------------------------
        allowed, regime, why = regime_ok(atr_rank, self._regimes())
        if not allowed:
            return make_result(self.name, reason=why)

        max_adx = knobs.number(knobs.MAX_ADX_ENV, 32.0)
        if not flat_enough(adx, max_adx):
            return make_result(
                self.name, reason=f"trending tape (ADX {float(adx):.0f})"
            )

        # --- stretch --------------------------------------------------
        stretch = (price - ema) / atr

        if stretch <= -settings["min_stretch"]:
            side = "BUY"
            stretched = -stretch
        elif stretch >= settings["min_stretch"]:
            side = "SELL"
            stretched = stretch
        else:
            return make_result(
                self.name, reason=f"No stretch ({stretch:+.2f} ATR from EMA)"
            )

        # --- exhaustion ----------------------------------------------
        if side == "BUY" and rsi > settings["rsi_buy"]:
            return make_result(
                self.name, side=side, reason=f"RSI(2) {rsi:.0f} not oversold"
            )
        if side == "SELL" and rsi < settings["rsi_sell"]:
            return make_result(
                self.name, side=side, reason=f"RSI(2) {rsi:.0f} not overbought"
            )

        # --- fresh extremity -----------------------------------------
        # A flush to a NEW low is the microstructure event; a stretched
        # pullback inside the range is just a quiet drift.
        if side == "BUY" and low_10 is not None and price > low_10:
            return make_result(
                self.name, side=side, reason="no fresh 10-bar low"
            )
        if side == "SELL" and high_10 is not None and price < high_10:
            return make_result(
                self.name, side=side, reason="no fresh 10-bar high"
            )

        # --- geometry (volatility scaled, cost floored) ---------------
        geometry = geometry_from_atr(atr_pct, settings["tp_atr"], settings["sl_atr"])
        if geometry is None:
            return make_result(
                self.name, reason="volatility too low to clear the cost floor"
            )
        tp_pct, sl_pct = geometry

        if side == "BUY":
            stop_loss = price * (1.0 - sl_pct)
            take_profit = price * (1.0 + tp_pct)
        else:
            stop_loss = price * (1.0 + sl_pct)
            take_profit = price * (1.0 - tp_pct)

        stop_loss = round_to_tick(stop_loss)
        take_profit = round_to_tick(take_profit)

        balance = num(analysis.get("balance"), 1.0) or 1.0
        allowed, reasons, lots = admit(
            price,
            take_profit,
            stop_loss,
            balance=balance,
            risk_pct=settings["risk_pct"],
            leverage=MAX_LEVERAGE,
        )
        if not allowed:
            return make_result(
                self.name, side=side, confidence=0, reason="; ".join(reasons)
            )

        # --- confidence ----------------------------------------------
        score = ConfidenceScore(50, "micro_flush")
        detail = [
            f"{stretched:.2f} ATR from EMA",
            f"RSI(2) {rsi:.0f}",
            f"target {100 * tp_pct:.2f}% / stop {100 * sl_pct:.2f}%",
        ]

        if stretched >= 2.0:
            score.add(15, "deep_stretch")
            detail.append("deep stretch (>= 2 ATR)")
        elif stretched >= 1.6:
            score.add(8, "clear_stretch")

        if side == "BUY" and rsi <= 3:
            score.add(15, "rsi_pinned_oversold")
            detail.append("RSI(2) pinned")
        elif side == "SELL" and rsi >= 97:
            score.add(15, "rsi_pinned_overbought")
            detail.append("RSI(2) pinned")

        if regime == "EXPANDED":
            score.add(8, "tradeable_range")
        if adx is not None and float(adx) <= 20:
            score.add(8, "dead_flat")
            detail.append(f"flat tape (ADX {float(adx):.0f})")

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=clamp(score.total),
            reason="; ".join(detail),
            structural_sl=stop_loss,
            structural_tp=take_profit,
            lots=lots,
            stretch_atr=stretched,
            regime=regime,
            **score.as_extra(),
        )
