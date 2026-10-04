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
- The trend filter uses AEGIS's own regime labels instead of the
  reference's slow EMA, so regime gating stays consistent across the
  roster.
- CROSS-AS-EVENT (2026-09-22 repair): the first port tested the cross
  as "macd above signal AND histogram > 0" — but histogram = macd -
  signal, so that is one condition written twice: a persistent STATE
  that stayed true for hours after the real cross. Entries chased
  extended moves (ETH scalp: 87 trades, PF 0.72; BTC shorts fired into
  oversold at RSI 25/36 and went 9.5% WR). The reference's cross_over
  semantics are restored via histogram_prev (sign flip this candle).
- ZERO-LINE CONTINUATION (reference restored): longs require macd > 0,
  shorts macd < 0, exactly the reference's own trend filter — the
  first port dropped it.
- SHORT RSI FLOOR (evidence-driven adaptation, reference has no
  equivalent): a fresh bearish cross is not taken while RSI14 < 35 —
  shorting into climactic oversold is where the ledger bled. The long
  side (59% WR on the same data) is untouched by design; the next
  round separates this floor's effect from the event fix.
- Confidence follows the standard additive pattern (base + confirmations,
  clamped), so it competes fairly under the per-strategy min_confidence
  config.
"""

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


class MACDMomentumStrategy(BaseStrategy):

    name = "MACD Momentum"

    MIN_SCORE = 60

    # Instance-level parameter defaults (named from the inline geometry
    # so get_symbol_params() can mould them per symbol).
    STOP_ATR_MULT = 1.25
    TP_R = 2.0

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
        histogram_prev = num(macd_payload.get("histogram_prev"))
        if macd_line is None or signal_line is None:
            return make_result(self.name, reason="Incomplete MACD")

        atr = num(indicators.get("atr14"))
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")

        # -------------------------------------------------
        # CROSS STATE — EVENT, not state.
        #
        # A fresh bullish cross happened THIS candle: histogram
        # flipped from <= 0 to > 0 (equivalently macd crossed above
        # signal). histogram = macd - signal, so the old
        # "above and histogram > 0" check was the same fact twice
        # and fired for the whole life of the separation.
        # Fail closed when the previous value is unavailable.
        # -------------------------------------------------
        if histogram is None or histogram_prev is None:
            return make_result(
                self.name,
                reason="Histogram history unavailable — cross event unknowable",
            )

        fresh_bull = histogram > 0 and histogram_prev <= 0
        fresh_bear = histogram < 0 and histogram_prev >= 0

        if not (fresh_bull or fresh_bear):
            return make_result(
                self.name,
                side="BUY" if macd_line > signal_line else (
                    "SELL" if macd_line < signal_line else None
                ),
                reason="No fresh MACD cross — histogram flipped sign on an "
                "earlier candle",
            )

        side = "BUY" if fresh_bull else "SELL"

        # -------------------------------------------------
        # ZERO-LINE CONTINUATION — the reference's own filter.
        # Momentum continuation longs are taken above zero only;
        # below-zero longs are bear-market bounces and the short
        # mirror is symmetric.
        # -------------------------------------------------
        if (side == "BUY" and macd_line <= 0) or (
            side == "SELL" and macd_line >= 0
        ):
            return make_result(
                self.name,
                side=side,
                reason="MACD not beyond zero — continuation filter rejects "
                "cross inside the old trend's territory",
            )

        # -------------------------------------------------
        # SHORT RSI FLOOR — never short climactic oversold.
        # The round ledger's losing shorts entered at RSI 25-36.
        # Longs have no mirror ceiling: MACD bullish crosses at high
        # RSI are breakout continuations, which the regime gate
        # already conditions.
        # -------------------------------------------------
        rsi = num(indicators.get("rsi14"))
        if side == "SELL" and rsi is not None and rsi < 35:
            return make_result(
                self.name,
                side=side,
                reason=f"RSI {rsi:.1f} oversold — short floor rejects "
                "knife-catch entry",
            )

        # -------------------------------------------------
        # TREND FILTER — AEGIS regime labels instead of a
        # slow EMA (documented deviation)
        # -------------------------------------------------
        regime = upper(analysis.get("regime"))
        trend = upper(analysis.get("trend"))

        score = ConfidenceScore(40, "fresh_cross")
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
        score.add(25, "regime_aligned")
        reasons.append("Regime aligned")

        if aligned_trend:
            score.add(15, "trend_aligned")
            reasons.append("Trend label aligned")

        # Momentum strength: how far the MACD has already moved past the
        # signal (in ATR units) — tiny separation means the cross is
        # still ambiguous around the zero line.
        separation = abs(macd_line - signal_line) / atr
        if separation >= 0.10:
            score.add(10, "macd_separation")
            reasons.append(f"MACD separation {separation:.2f} ATR")

        confidence = clamp(score.total)

        # Geometry: entry at price, stop STOP_ATR_MULT x ATR behind,
        # target TP_R (per-symbol mouldable; defaults keep old 1.25/2.0).
        stop_distance = self.STOP_ATR_MULT * atr
        if side == "BUY":
            structural_sl = price - stop_distance
            structural_tp = price + self.TP_R * stop_distance
        else:
            structural_sl = price + stop_distance
            structural_tp = price - self.TP_R * stop_distance

        return self._valid(
            side,
            confidence,
            ", ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            **score.as_extra(),
        )
