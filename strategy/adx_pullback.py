"""ADX Pullback strategy — trend continuation on pullbacks, ported.

Reference: the Wilder ADX trend-following family (J. Welles Wilder,
"New Concepts in Technical Trading Systems"; the ADX + EMA pullback
pattern in the backtrader/freqtrade corpora). Canonical pattern: when
ADX confirms an established trend, buy pullbacks to the fast EMA inside
an uptrend and sell the mirror in a downtrend — entering with the trend
on weakness, not strength.

Why this port: the legacy Pullback strategy gates on its own structure-
detector payload; nothing in the roster gates entries on trend STRENGTH
(ADX) before a pullback entry. ADX gating is a filter no other strategy
uses.

AEGIS adaptations (documented deviations):
- ADX(14), the DI lines, and ATR(14) are computed in-house from the
  analysis candles via Wilder's smoothing (the indicator engine's adx14
  payload is detector-shaped and may be absent in backtest payloads).
- Exits are engine-managed: entry + structural levels only, with the
  roster's fee-wall floor.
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

ADX_PERIOD = 14
ADX_TREND_BAR = 25.0     # Wilder's trend confirmation bar
ADX_FRESH_BAR = 20.0     # below this = no trend, refuse the setup
EMA_PERIOD = 20
ATR_PERIOD = 14
MIN_STOP_FRACTION = 0.0025   # fee-wall floor (same bar as Donchian)
STOP_ATR_MULT = 1.25
TP_R = 2.0
MIN_CANDLES = 2 * ADX_PERIOD + 2


def _wilders_smoothing(values, period):
    """Wilder's smoothing (RMA); first value = SMA of the first `period`."""
    if len(values) < period:
        return None
    result = [sum(values[:period]) / period]
    for value in values[period:]:
        result.append((result[-1] * (period - 1) + value) / period)
    return result


def _dm_tr(candles):
    """Per-bar +/-DM and True Range lists from candle dicts."""
    highs = [num(c.get("high")) for c in candles]
    lows = [num(c.get("low")) for c in candles]
    closes = [num(c.get("close")) for c in candles]
    if any(v is None for v in highs + lows + closes):
        return None, None, None
    plus_dm, minus_dm, trs = [], [], []
    for i in range(1, len(candles)):
        up = highs[i] - highs[i - 1]
        down = lows[i - 1] - lows[i]
        plus_dm.append(up if up > down and up > 0 else 0.0)
        minus_dm.append(down if down > up and down > 0 else 0.0)
        trs.append(
            max(
                highs[i] - lows[i],
                abs(highs[i] - closes[i - 1]),
                abs(lows[i] - closes[i - 1]),
            )
        )
    return plus_dm, minus_dm, trs


def _di_lines(candles):
    """(plus_di, minus_di) latest values, Wilder-smoothed; None-safe."""
    plus_dm, minus_dm, trs = _dm_tr(candles)
    if plus_dm is None:
        return None, None
    atr = _wilders_smoothing(trs, ATR_PERIOD)
    if atr is None or not atr or atr[-1] <= 0:
        return None, None
    plus = _wilders_smoothing(plus_dm, ADX_PERIOD)
    minus = _wilders_smoothing(minus_dm, ADX_PERIOD)
    if plus is None or minus is None:
        return None, None
    return 100.0 * plus[-1] / atr[-1], 100.0 * minus[-1] / atr[-1]


def _adx_and_atr(candles):
    """(adx, atr) via Wilder's method; (None, atr) when ADX lacks depth."""
    plus_dm, minus_dm, trs = _dm_tr(candles)
    if plus_dm is None:
        return None, None
    atr_series = _wilders_smoothing(trs, ATR_PERIOD)
    if atr_series is None or not atr_series or atr_series[-1] <= 0:
        return None, None
    atr = atr_series[-1]
    plus = _wilders_smoothing(plus_dm, ADX_PERIOD)
    minus = _wilders_smoothing(minus_dm, ADX_PERIOD)
    if plus is None or minus is None:
        return None, atr
    dx = []
    for pdi_raw, mdi_raw in zip(plus, minus):
        denom = pdi_raw + mdi_raw
        if denom <= 0:
            dx.append(0.0)
        else:
            pdi = 100.0 * pdi_raw / atr_series[len(dx)]
            mdi = 100.0 * mdi_raw / atr_series[len(dx)]
            dx.append(100.0 * abs(pdi - mdi) / (pdi + mdi))
    adx = _wilders_smoothing(dx, ADX_PERIOD)
    return (adx[-1] if adx else None), atr


def _ema(candles, period):
    """Latest EMA value; None when the data is too short."""
    closes = [num(c.get("close")) for c in candles]
    if any(v is None for v in closes) or len(closes) < period + 1:
        return None
    k = 2.0 / (period + 1)
    ema = sum(closes[:period]) / period
    for close in closes[period:]:
        ema = close * k + ema * (1 - k)
    return ema


class ADXPullbackStrategy(BaseStrategy):

    name = "ADX Pullback"

    MIN_SCORE = 60

    def evaluate(self, analysis):
        analysis = safe_dict(analysis)

        price = resolve_price(analysis)
        if price is None:
            return make_result(self.name, reason="No price")

        candles = analysis.get("candles") or []
        if len(candles) < MIN_CANDLES:
            return make_result(
                self.name, reason=f"Need {MIN_CANDLES}+ candles"
            )

        # -------------------------------------------------
        # TREND STRENGTH — in-house Wilder ADX
        # -------------------------------------------------
        adx, atr = _adx_and_atr(candles)
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")
        if adx is None:
            return make_result(self.name, reason="Need more candles for ADX")
        if adx < ADX_FRESH_BAR:
            return make_result(
                self.name,
                reason=f"No trend: ADX {adx:.1f} < {ADX_FRESH_BAR}",
            )

        # -------------------------------------------------
        # PULLBACK: price revisits the fast EMA
        # -------------------------------------------------
        close = num(candles[-1].get("close"))
        ema = _ema(candles, EMA_PERIOD)
        if close is None or ema is None:
            return make_result(self.name, reason="No close/EMA")

        side = "BUY" if close >= ema else "SELL"

        # -------------------------------------------------
        # DIRECTION — the DI lines define the trend side
        # -------------------------------------------------
        plus_di, minus_di = _di_lines(candles)
        if plus_di is None or minus_di is None:
            return make_result(self.name, reason="No DI lines")
        trend_side = "BUY" if plus_di > minus_di else "SELL"
        if side != trend_side:
            return make_result(
                self.name,
                side=side,
                reason="Pullback against the DI trend direction",
            )

        # -------------------------------------------------
        # CONFIRMATION SCORING
        # -------------------------------------------------
        score = 40  # ADX trend + EMA touch in the DI direction
        reasons = [
            f"ADX {adx:.1f}",
            f"{'Bull' if side == 'BUY' else 'Bear'} EMA{EMA_PERIOD} pullback",
        ]

        regime = upper(analysis.get("regime"))
        aligned = (side == "BUY" and regime == "TRENDING_BULL") or (
            side == "SELL" and regime == "TRENDING_BEAR"
        )
        if aligned:
            score += 20
            reasons.append("Regime aligned")

        trend = upper(analysis.get("trend"))
        if (side == "BUY" and trend == "BULLISH") or (
            side == "SELL" and trend == "BEARISH"
        ):
            score += 12
            reasons.append("Trend label aligned")

        momentum = upper(analysis.get("momentum"))
        if (side == "BUY" and momentum in ("BULLISH", "STRONG_BULLISH")) or (
            side == "SELL" and momentum in ("BEARISH", "STRONG_BEARISH")
        ):
            score += 8
            reasons.append("Momentum aligned")

        if score < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=clamp(score),
                reason=f"Score {score} below floor {self.MIN_SCORE}",
            )

        # -------------------------------------------------
        # FEE WALL — same floor as the rest of the roster
        # -------------------------------------------------
        stop_distance = STOP_ATR_MULT * atr
        if stop_distance < MIN_STOP_FRACTION * close:
            return make_result(
                self.name,
                side=side,
                reason=(
                    f"Stop {stop_distance:.4f} below the fee-wall floor "
                    f"({MIN_STOP_FRACTION * close:.4f})"
                ),
            )

        confidence = clamp(score)
        if side == "BUY":
            structural_sl = close - stop_distance
            structural_tp = close + TP_R * stop_distance
        else:
            structural_sl = close + stop_distance
            structural_tp = close - TP_R * stop_distance

        return self._valid(
            side,
            confidence,
            ", ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
        )
