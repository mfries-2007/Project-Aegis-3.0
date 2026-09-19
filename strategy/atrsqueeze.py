"""
ATR Squeeze Breakout strategy.

Trades the compression -> expansion transition: Bollinger width in
the bottom of its lookback range (the squeeze) followed by a close
outside the band. Direction is the breakout side, confirmed by the
existing trend/vote layer. Structural SL sits back inside the band;
TP uses the engine's 2R fallback.
"""

import numpy as np

from indicators.numpy_engine import bollinger
from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)


class ATRSqueezeStrategy(BaseStrategy):

    name = "ATR Squeeze"

    MIN_SCORE = 60

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if len(candles) < 40:
            return make_result(self.name, reason="Need 40+ candles")

        indicators = safe_dict(analysis.get("indicators"))
        atr = num(indicators.get("atr14"))
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")

        # The analysis dict already carries the exact Bollinger band
        # this strategy needs (pandas live, verified series/numpy in
        # backtests) — recomputing it here rebuilt a full-window
        # array on every candle for the same numbers.
        band = indicators.get("bollinger") or bollinger(candles, 20)
        if not band:
            return make_result(self.name, reason="No Bollinger band")

        band_upper = num(band.get("upper"))
        band_lower = num(band.get("lower"))
        band_middle = num(band.get("middle"))
        if band_upper is None or band_lower is None or band_middle is None:
            return make_result(self.name, reason="Incomplete band")

        width = band_upper - band_lower
        if width <= 0:
            return make_result(self.name, reason="Degenerate band")

        # -------------------------------------------------
        # SQUEEZE: current width in the bottom third of the
        # recent width history.
        # -------------------------------------------------

        # SQUEEZE: current width in the bottom third of the recent
        # width history. Vectorized form of the original loop: same
        # 20-wide windows over the last 60 candles, population std
        # (ddof=0) x 4, and the loop's final window was never used.
        # Windows with missing closes produce NaN and are excluded,
        # exactly like the loop's skip.
        closes_tail = np.array(
            [
                v if v is not None else np.nan
                for v in (
                    num(c.get("close")) for c in candles[-60:]
                )
            ],
            dtype=float,
        )
        windows = np.lib.stride_tricks.sliding_window_view(
            closes_tail, 20
        )
        with np.errstate(invalid="ignore"):
            widths = windows.std(axis=1, ddof=0) * 4.0
        widths = widths[:-1]
        widths = widths[np.isfinite(widths)]
        if len(widths) < 10:
            return make_result(
                self.name,
                reason="Not enough history for width ranking",
            )

        current_rank = sum(1 for w in widths if w < width) / len(widths)
        if current_rank > 0.35:
            return make_result(
                self.name,
                reason=(
                    f"Width rank {current_rank:.0%} — no squeeze"
                ),
            )

        # -------------------------------------------------
        # BREAKOUT DIRECTION: close outside the band.
        # -------------------------------------------------

        last_close = num(candles[-1].get("close"), price)
        if last_close > band_upper:
            side = "BUY"
        elif last_close < band_lower:
            side = "SELL"
        else:
            return make_result(
                self.name,
                reason="Close inside the band — no expansion yet",
            )

        score = 55
        reasons = [
            f"Squeeze (width rank {current_rank:.0%})",
            "Close outside band",
        ]

        # Trend agreement from the existing analysis layer.
        trend = upper(analysis.get("trend"))
        momentum = upper(analysis.get("momentum"))
        bullish = side == "BUY"
        if trend == ("BULLISH" if bullish else "BEARISH"):
            score += 20
            reasons.append("Trend aligned")
        if momentum == (
            "STRONG_BULLISH" if bullish else "STRONG_BEARISH"
        ):
            score += 15
            reasons.append("Strong momentum")
        elif momentum == ("BULLISH" if bullish else "BEARISH"):
            score += 10

        # Tighter squeeze = more energy on release.
        if current_rank <= 0.15:
            score += 10
            reasons.append("Deep squeeze")

        if score < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=clamp(score),
                reason=f"Score {score} below floor {self.MIN_SCORE}",
            )

        sl_dist = 0.75 * atr
        # SL back inside the band (at the middle).
        structural_sl = band_middle
        risk = abs(price - structural_sl)
        if risk <= 0:
            return make_result(self.name, reason="Degenerate risk")
        structural_tp = (
            price + 2 * risk if bullish else price - 2 * risk
        )

        return make_result(
            self.name,
            valid=True,
            side=side,
            confidence=clamp(score),
            reason="; ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
        )
