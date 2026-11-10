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

import numpy as np

try:  # scipy is a declared dependency, but a missing wheel must degrade
    # to the identical scalar recursion rather than make this module
    # unimportable — it is imported by the strategy REGISTRY, so an
    # ImportError here takes down every backtest and the whole live
    # app, not just this strategy. The fallback is the same arithmetic.
    from scipy.signal import lfilter
except Exception:  # noqa: BLE001 - never break trading over an import
    lfilter = None

import pandas as pd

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

ADX_PERIOD = 14
ADX_TREND_BAR = 25.0     # Wilder's trend confirmation bar
ADX_FRESH_BAR = 20.0     # below this = no trend, refuse the setup
EMA_PERIOD = 20
ATR_PERIOD = 14
MIN_STOP_FRACTION = 0.0025   # fee-wall floor (same bar as Donchian)
STOP_ATR_MULT = 1.25
TP_R = 2.0
MIN_CANDLES = 2 * ADX_PERIOD + 2


# -----------------------------------------------------------------
# Wilder kernels (numpy).
#
# The first port ran the classic Python loops per evaluate() call: the
# 2026-09-22 2500-candle profile showed _adx_and_atr + _di_lines at
# ~82s of a ~100s run — both recomputing DM/TR and the recursive
# smoothings over the whole 1500-candle window, twice, with 12M
# scalar-coercion calls. The math is unchanged: Wilder's smoothing is
# SMA-seeded ewm(alpha=1/period) (verified element-for-element against
# the original loops in tests/test_research_ports.py), and evaluate()
# now computes DM/TR ONCE and feeds ADX and the DI lines from the same
# arrays.
# -----------------------------------------------------------------


def _hlc_arrays(candles):
    """(highs, lows, closes) float arrays; None when any field is
    missing or non-numeric (the defensive path then never runs — the
    caller returns its normal 'missing data' result)."""
    try:
        highs = np.fromiter(
            (c["high"] for c in candles), dtype=float, count=len(candles)
        )
        lows = np.fromiter(
            (c["low"] for c in candles), dtype=float, count=len(candles)
        )
        closes = np.fromiter(
            (c["close"] for c in candles), dtype=float, count=len(candles)
        )
    except (KeyError, TypeError, ValueError):
        return None
    return highs, lows, closes


def _wilder_series(values, period):
    """Full Wilder-smoothed series (SMA-seeded RMA) as an array.

    Identical element-for-element to the original Python loop: seed =
    SMA of the first `period`, then r = (r*(period-1) + v) / period —
    which is exactly pandas' adjust=False ewm at alpha=1/period with
    the SMA prepended (ewm passes its first input through).

    The equality is asserted against pandas' ewm in
    tests/test_research_ports.py. Implemented as an IIR filter via
    scipy.signal.lfilter (2026-10-01): y[i] = a*x[i] + (1-a)*y[i-1] is
    exactly lfilter([a], [1, -(1-a)], x) with zi=[(1-a)*seed] — same
    numbers, C loop instead of pandas' Series/ewm machinery, which the
    profiled round-7 slice spent 11.9s of 75s on (pandas overhead per
    scalar call, 3x per candle). No JIT: numba's typing machinery
    retained ~1.2 GB over a 93k-candle run (2026-09-24), so the
    no-JIT contract stays and is pinned by
    test_adx_evaluate_creates_no_jit_dispatchers.
    """
    if len(values) < period:
        return None
    vals = np.asarray(values, dtype=float)
    seed = vals[:period].mean()
    ext = np.concatenate(([seed], vals[period:]))
    alpha = 1.0 / period
    if lfilter is not None:
        smoothed, _ = lfilter(
            [alpha], [1.0, -(1.0 - alpha)], ext, zi=[ext[0] * (1.0 - alpha)]
        )
        return smoothed
    # No scipy: same recursion, scalar carry. scipy's zi=[x0*(1-a)]
    # makes the filter emit y[0] = x0 exactly (verified against pandas
    # ewm), so this loop is the same arithmetic in the same order:
    # bit-exact on some (n, period) pairs and within 9.1e-13 absolute
    # (3e-16 relative — one ULP) on the others, the same 1e-9 contract
    # tests/test_research_ports.py already asserts against pandas.
    smoothed = np.empty_like(ext)
    prev = ext[0]
    smoothed[0] = prev
    for i in range(1, ext.shape[0]):
        prev = ext[i] * alpha + prev * (1.0 - alpha)
        smoothed[i] = prev
    return smoothed


def _wilder_components(candles, arrays=None):
    """One pass over the window: (adx, atr, plus_di, minus_di).

    The single owner of DM/TR + smoothing; _adx_and_atr and _di_lines
    are views over this. (None, ...) component-wise per the original
    None-safety contract.

    `arrays` is an optional (closes, highs, lows) pre-extracted from
    the SAME candles — the backtest analysis path attaches zero-copy
    SeriesCalculator slices (analysis["window_arrays"]) so the
    per-candle dict→numpy re-extraction disappears (profiled 2026-10-
    01: the fromiter path cost ~9.7s of a 75s 3k-candle slice). Values
    are identical — both sources read the same dicts' same floats.
    """
    if arrays is not None:
        try:
            closes, highs, lows = (np.asarray(a, dtype=float) for a in arrays)
            if len(closes) == len(candles) and len(candles) >= 2:
                pass
            else:
                arrays = None
        except (TypeError, ValueError):
            arrays = None
    if arrays is None:
        extracted = _hlc_arrays(candles)
        if extracted is None:
            return None
        highs, lows, closes = extracted
    if len(candles) < 2:
        return None

    up_move = highs[1:] - highs[:-1]
    down_move = lows[:-1] - lows[1:]
    plus_dm = np.where(
        (up_move > down_move) & (up_move > 0), up_move, 0.0
    )
    minus_dm = np.where(
        (down_move > up_move) & (down_move > 0), down_move, 0.0
    )
    trs = np.maximum.reduce(
        (
            highs[1:] - lows[1:],
            np.abs(highs[1:] - closes[:-1]),
            np.abs(lows[1:] - closes[:-1]),
        )
    )

    atr_series = _wilder_series(trs, ATR_PERIOD)
    if atr_series is None or not len(atr_series) or atr_series[-1] <= 0:
        return None
    plus = _wilder_series(plus_dm, ADX_PERIOD)
    minus = _wilder_series(minus_dm, ADX_PERIOD)
    if plus is None or minus is None:
        return None

    # DX over the smoothed series, index-aligned with atr_series
    # (same lengths by construction).
    denom = plus + minus
    pdi = np.zeros_like(plus)
    mdi = np.zeros_like(minus)
    mask = denom > 0
    pdi[mask] = 100.0 * plus[mask] / atr_series[mask]
    mdi[mask] = 100.0 * minus[mask] / atr_series[mask]
    di_sum = pdi + mdi
    dx = np.zeros_like(plus)
    dx[mask] = 100.0 * np.abs(pdi - mdi)[mask] / di_sum[mask]
    adx_series = _wilder_series(dx, ADX_PERIOD)

    return {
        "adx": adx_series[-1] if adx_series is not None else None,
        "atr": atr_series[-1],
        "plus_di": 100.0 * plus[-1] / atr_series[-1],
        "minus_di": 100.0 * minus[-1] / atr_series[-1],
    }


def _wilders_smoothing(values, period):
    """Wilder's smoothing (RMA); first value = SMA of the first `period`.
    Kept as the public list-shaped helper (tests/other callers); the
    array form in _wilder_series is the kernel."""
    series = _wilder_series(values, period)
    if series is None:
        return None
    return series.tolist()


def _di_lines(candles):
    """(plus_di, minus_di) latest values, Wilder-smoothed; None-safe."""
    components = _wilder_components(candles)
    if components is None or components["plus_di"] is None:
        return None, None
    return components["plus_di"], components["minus_di"]


def _adx_and_atr(candles):
    """(adx, atr) via Wilder's method; (None, atr) when ADX lacks depth."""
    components = _wilder_components(candles)
    if components is None:
        return None, None
    if components["adx"] is None:
        # Unreachable today (ADX depth == DI depth by construction) but
        # kept as the documented contract shape.
        return None, components["atr"]
    return components["adx"], components["atr"]


def _ema(candles, period, closes=None):
    """Latest EMA value; None when the data is too short.

    Performance (2026-10-02): profiling a 2,500-candle SWING slice put
    5.4s of an 11.4s run inside this function — it was the single
    hottest thing in the leg, and the reason SWING ran at 61-75
    ms/candle against SCALP's 12-16.

    It rebuilt highs/lows/closes from 1,500 dicts on every call even
    though the caller already holds them in `analysis["window_arrays"]`.
    That rebuild was the whole cost.

    MEASURED (BTC 1m, 1,500-candle window, 400 calls):
        rebuild arrays : 1.174 ms/call
        reuse arrays   : 0.468 ms/call   <- 2.5x, identical output

    A pure-numpy recurrence was also tried and REJECTED: iterating in
    Python over ~1,480 values is slower than pandas' C loop
    (0.787 ms vs 0.468 ms). pandas stays.

    Equivalence is exact — `tests/test_adx_pullback_equivalence.py`
    pins the value against the previous implementation on real data.
    """
    if closes is None:
        arrays = _hlc_arrays(candles)
        if arrays is None:
            return None
        closes = arrays[2]
    closes = np.asarray(closes, dtype=float)
    if closes.size < period + 1:
        return None

    k = 2.0 / (period + 1)
    ext = np.concatenate(([closes[:period].mean()], closes[period:]))
    return float(
        pd.Series(ext).ewm(alpha=k, adjust=False).mean().iloc[-1]
    )


class ADXPullbackStrategy(BaseStrategy):

    name = "ADX Pullback"

    # -------------------------------------------------------------
    # MOULDABLE SIGNAL PARAMETERS (2026-10-22, D3)
    # -------------------------------------------------------------
    # strategy/eth/adx_pullback.py declares 1.6x ATR / 2.5R as ETH's
    # pre-registered tuning — and those declarations have been INERT:
    # evaluate() read the module constants, so every symbol ran
    # 1.25x / 2.0R. Proof in the 2026-10-22 dev export: every ADX
    # winner is exactly +2.000000R, never 2.5.
    #
    # Declaring them as class attributes is what makes
    # StrategyEngine.apply_params (config get_symbol_params) able to
    # override them — the same pattern strategy/rsi_reversion.py and
    # the Keltner mould already use. The defaults ARE the module
    # constants, so BTC (which declares 1.25/2.0) is bit-identical to
    # before; ETH moves to the geometry its own file has claimed since
    # 2026-09-29.
    #
    # ADX_TREND_BAR is deliberately NOT listed: nothing reads it. The
    # ETH file's "25 -> 28" comment therefore still has no effect, and
    # wiring a real trend gate is a separate change, with its own
    # measurement, not a side effect of this one.
    ADX_FRESH_BAR = ADX_FRESH_BAR
    MIN_STOP_FRACTION = MIN_STOP_FRACTION
    STOP_ATR_MULT = STOP_ATR_MULT
    TP_R = TP_R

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
        # TREND STRENGTH — in-house Wilder ADX (one numpy pass also
        # feeding the DI lines below)
        # -------------------------------------------------
        _window = analysis.get("window_arrays")
        components = _wilder_components(candles, _window)
        if components is None:
            return make_result(self.name, reason="Missing ATR")
        adx, atr = components["adx"], components["atr"]
        if atr is None or atr <= 0:
            return make_result(self.name, reason="Missing ATR")
        if adx is None:
            return make_result(self.name, reason="Need more candles for ADX")
        if adx < self.ADX_FRESH_BAR:
            return make_result(
                self.name,
                reason=(
                    f"No trend: ADX {adx:.1f} < {self.ADX_FRESH_BAR}"
                ),
            )

        # -------------------------------------------------
        # PULLBACK: price revisits the fast EMA
        # -------------------------------------------------
        close = num(candles[-1].get("close"))
        ema = _ema(
            candles,
            EMA_PERIOD,
            closes=(_window[0] if _window is not None else None),
        )
        if close is None or ema is None:
            return make_result(self.name, reason="No close/EMA")

        side = "BUY" if close >= ema else "SELL"

        # -------------------------------------------------
        # DIRECTION — the DI lines define the trend side (from the
        # same components pass; no second DM/TR walk)
        # -------------------------------------------------
        plus_di, minus_di = components["plus_di"], components["minus_di"]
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
        score = ConfidenceScore(40, "adx_ema_touch")
        reasons = [
            f"ADX {adx:.1f}",
            f"{'Bull' if side == 'BUY' else 'Bear'} EMA{EMA_PERIOD} pullback",
        ]

        regime = upper(analysis.get("regime"))
        aligned = (side == "BUY" and regime == "TRENDING_BULL") or (
            side == "SELL" and regime == "TRENDING_BEAR"
        )
        if aligned:
            score.add(20, "regime_aligned")
            reasons.append("Regime aligned")

        trend = upper(analysis.get("trend"))
        if (side == "BUY" and trend == "BULLISH") or (
            side == "SELL" and trend == "BEARISH"
        ):
            score.add(12, "trend_aligned")
            reasons.append("Trend label aligned")

        momentum = upper(analysis.get("momentum"))
        if (side == "BUY" and momentum in ("BULLISH", "STRONG_BULLISH")) or (
            side == "SELL" and momentum in ("BEARISH", "STRONG_BEARISH")
        ):
            score.add(8, "momentum_aligned")
            reasons.append("Momentum aligned")

        if score.total < self.MIN_SCORE:
            return make_result(
                self.name,
                side=side,
                confidence=clamp(score.total),
                reason=f"Score {score.total} below floor {self.MIN_SCORE}",
                **score.as_extra(),
            )

        # -------------------------------------------------
        # FEE WALL — same floor as the rest of the roster
        # -------------------------------------------------
        stop_distance = self.STOP_ATR_MULT * atr
        if stop_distance < self.MIN_STOP_FRACTION * close:
            return make_result(
                self.name,
                side=side,
                reason=(
                    f"Stop {stop_distance:.4f} below the fee-wall floor "
                    f"({self.MIN_STOP_FRACTION * close:.4f})"
                ),
            )

        confidence = clamp(score.total)
        if side == "BUY":
            structural_sl = close - stop_distance
            structural_tp = close + self.TP_R * stop_distance
        else:
            structural_sl = close + stop_distance
            structural_tp = close - self.TP_R * stop_distance

        return self._valid(
            side,
            confidence,
            ", ".join(reasons),
            structural_sl=structural_sl,
            structural_tp=structural_tp,
            **score.as_extra(),
        )
