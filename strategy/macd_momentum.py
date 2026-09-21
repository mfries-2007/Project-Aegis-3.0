"""MACD Momentum strategy — ported from the freqtrade strategies corpus.

Reference: freqtrade's MACDStrategy (github.com/freqtrade/freqtrade,
strategies/), the canonical MACD-cross-with-trend-filter retail bot
pattern: enter long when the MACD line crosses above its signal line
inside an established uptrend, short the mirror. No strategy in this
repository used the MACD payload the indicator engine already computes,
which is exactly the kind of orthogonal momentum signal the roster was
missing after the Trend Following retirement.

AEGIS adaptations (documented deviations from the reference):
- The engine manages exits (stop/target from structural levels), so the
  strategy supplies entry + geometry only, like every strategy here.
- The trend filter uses AEGIS's own regime/trend labels instead of a
  slow EMA, so regime gating stays consistent across the roster.
- Confidence follows the standard additive pattern (base + confirmations,
  clamped), so it competes fairly under the per-strategy min_confidence
  config.
"""

from strategy.base_strategy import BaseStrategy
from strategy.helpers import (
    clamp,
    make_result,
    num,
    resolve_price,
    safe_dict,
    upper,
)


class MACDMomentumStrategy(BaseStrategy):

    name = "MACD Momentum"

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
        macd_payload = indicators.get("macd")
        if not isinstance(macd_payload, dict):
            return make_result(self.name, reason="No MACD payload")

        macd_line = num(macd_payload.get("macd"))
        signal_line = num(macd_payload.get("signal"))
        histogram = num(macd_payload.get("histogram"))
        if macd_line is None or signal_line is None:
            return make_result(self.name, reason="Incomplete MACD")

        atr = num(indicators.get("atr14"))
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")

        # -------------------------------------------------
        # CROSS STATE — the freqtrade reference's core rule
        # -------------------------------------------------
        above = macd_line > signal_line
        below = macd_line < signal_line
        fresh_bull = above and histogram > 0
        fresh_bear = below and histogram < 0

        if not (fresh_bull or fresh_bear):
            return make_result(
                self.name,
                side="BUY" if above else ("SELL" if below else None),
                reason=(
                    "No fresh MACD cross — histogram not confirming the "
                    "signal-line position"
                ),
            )

        side = "BUY" if fresh_bull else "SELL"

        # -------------------------------------------------
        # TREND FILTER — AEGIS regime labels instead of a
        # slow EMA (documented deviation)
        # -------------------------------------------------
        regime = upper(analysis.get("regime"))
        trend = upper(analysis.get("trend"))

        score = 40  # fresh cross in the right direction
        reasons = ["Fresh MACD cross"]

        aligned_regime = (side == "BUY" and regime == "TRENDING_BULL") or (
            side == "SELL" and regime == "TRENDING_BEAR"
        )
        aligned_trend = (side == "BUY" and trend == "BULLISH") or (
            side == "SELL" and trend == "BEARISH"
        )

        if not aligned_regime:
            return make_result(
                self.name,
                side=side,
                reason=f"Regime {regime or 'UNKNOWN'} does not support {side}",
            )
        score += 25
        reasons.append("Regime aligned")

        if aligned_trend:
            score += 15
            reasons.append("Trend label aligned")

        # Momentum strength: how far the MACD has already moved past the
        # signal (in ATR units) — tiny separation means the cross is
        # still ambiguous around the zero line.
        separation = abs(macd_line - signal_line) / atr
        if separation >= 0.10:
            score += 10
            reasons.append(f"MACD separation {separation:.2f} ATR")

        confidence = clamp(score)

        # Geometry: entry at price, stop 1.25x ATR behind, target 2R.
        stop_distance = 1.25 * atr
        if side == "BUY":
            structural_sl = price - stop_distance
            structural_tp = price + 2.0 * stop_distance
        else:
            structural_sl = price + stop_distance
            structural_tp = price - 2.0 * stop_distance

        return self._valid(
            side,
            confidence,
            ", ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
        )
