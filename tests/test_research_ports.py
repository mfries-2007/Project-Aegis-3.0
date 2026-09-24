"""The two research-candidate ports: Squeeze Breakout + ADX Pullback.

Fixtures are hand-built payload dicts matching the real analyze() shape
(same pattern as tests/test_ported_strategies.py).
"""
import gc

import pytest

from strategy.adx_pullback import (
    ADXPullbackStrategy,
    _adx_and_atr,
    _di_lines,
    _ema,
    _wilder_components,
    _wilders_smoothing,
)
from strategy.squeeze_breakout import SqueezeBreakoutStrategy, _coil_extremes


def _candle(i, base=64000.0, spread=8.0):
    """Synthetic candle at index i (used for length padding)."""
    return {
        "time": i * 60,
        "open": base,
        "high": base + spread,
        "low": base - spread,
        "close": base,
    }


def _trend_candles(n=60, start=64000.0, step=6.0, spread=4.0):
    """Rising candles: a clean uptrend for ADX/DI fixtures."""
    out = []
    for i in range(n):
        base = start + i * step
        out.append(
            {
                "time": i * 60,
                "open": base,
                "high": base + spread,
                "low": base - spread,
                "close": base,
            }
        )
    return out


def _analysis(candles, price=None, regime="TRENDING_BULL", extra=None):
    payload = {
        "price": price if price is not None else candles[-1]["close"],
        "candles": candles,
        "regime": regime,
        "trend": "BULLISH",
        "momentum": "BULLISH",
        "indicators": {"atr14": 10.0},
    }
    if extra:
        payload.update(extra)
    return payload


# ---------------------------------------------------------------
# Squeeze Breakout
# ---------------------------------------------------------------


def test_coil_extremes_exclude_breakout_candle():
    candles = [_candle(i) for i in range(25)]
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    ch, cl = _coil_extremes(candles, 20)
    # Window is candles[-21:-1] -> the final candle is excluded.
    assert ch == max(highs[:-1])
    assert cl == min(lows[:-1])


def test_squeeze_refuses_without_expansion():
    # Coil compressed, last candle inside the coil -> no trade.
    candles = _trend_candles(40, step=0.5, spread=2.0)
    analysis = _analysis(candles, extra={"indicators": {"atr14": 10.0}})
    result = SqueezeBreakoutStrategy().evaluate(analysis)
    assert result["valid"] is False


def test_squeeze_valid_buy_above_coil():
    candles = _trend_candles(40, step=0.5, spread=2.0)  # tight coil
    # Expansion: the LAST candle closes beyond the coil high (the coil
    # window excludes it, so raising it cannot move the coil).
    candles[-1].update({"close": 64060.0, "high": 64062.0, "open": 64020.0})
    analysis = _analysis(
        candles, price=64060.0,
        # ATR 200 so the 1.25x stop clears the 0.25%-of-price fee floor.
        extra={"indicators": {"atr14": 200.0, "adx14": 25.0}},
    )
    result = SqueezeBreakoutStrategy().evaluate(analysis)
    assert result["valid"] is True
    assert result["side"] == "BUY"
    assert result["structural_tp"] > result["structural_sl"]


def test_squeeze_refuses_wide_coil():
    candles = _trend_candles(40, step=6.0, spread=8.0)  # wide range
    analysis = _analysis(candles, extra={"indicators": {"atr14": 10.0}})
    result = SqueezeBreakoutStrategy().evaluate(analysis)
    assert result["valid"] is False
    assert "No squeeze" in result["reason"]


def test_squeeze_fee_wall_declines():
    # Nearly flat candles keep the coil compressed even at ATR 0.01;
    # the last candle still expands beyond the coil so the only
    # remaining blocker is the fee wall.
    candles = _trend_candles(40, step=0.0, spread=0.005)
    candles[-1].update({"close": 64001.0, "high": 64001.5, "open": 64000.0})
    analysis = _analysis(
        candles,
        extra={"indicators": {"atr14": 0.01, "adx14": 25.0}},
    )
    result = SqueezeBreakoutStrategy().evaluate(analysis)
    assert result["valid"] is False
    assert "fee-wall" in result["reason"]


# ---------------------------------------------------------------
# ADX Pullback
# ---------------------------------------------------------------


def test_adx_computes_on_trending_candles():
    candles = _trend_candles(60)
    adx, atr = _adx_and_atr(candles)
    assert adx is not None and adx > 20
    assert atr is not None and atr > 0


def test_di_lines_favor_bull_trend():
    candles = _trend_candles(60)
    plus_di, minus_di = _di_lines(candles)
    assert plus_di > minus_di
    ema = _ema(candles, 20)
    assert ema is not None


def test_adx_pullback_refuses_low_adx():
    # Chop: alternating candles -> low ADX.
    candles = []
    for i in range(40):
        base = 64000.0 + (5.0 if i % 2 else -5.0)
        candles.append(_candle(i, base=base, spread=3.0))
    analysis = _analysis(candles)
    result = ADXPullbackStrategy().evaluate(analysis)
    assert result["valid"] is False


def test_adx_pullback_valid_on_trend_pullback():
    # Small price scale: in-house ATR ~1.0 -> 1.25x stop clears the
    # 0.25%-of-price fee floor. Uptrend keeps close above the EMA (BUY
    # side) with +DI dominant (trend side BUY).
    candles = _trend_candles(60, start=100.0, step=0.6, spread=0.4)
    analysis = _analysis(candles)
    result = ADXPullbackStrategy().evaluate(analysis)
    assert result["valid"] is True
    assert result["side"] == "BUY"
    assert result["structural_tp"] > result["structural_sl"]
    assert "fee-wall" not in result["reason"]


def test_adx_pullback_needs_minimum_candles():
    analysis = _analysis(_trend_candles(20))
    result = ADXPullbackStrategy().evaluate(analysis)
    assert result["valid"] is False
    assert "candles" in result["reason"]


def test_both_strategies_expose_names():
    assert SqueezeBreakoutStrategy().name == "Squeeze Breakout"
    assert ADXPullbackStrategy().name == "ADX Pullback"


# ---------------------------------------------------------------
# Wilder kernel equivalence (2026-09-22 vectorization)
#
# The original per-evaluate Python loops were replaced by numpy + a
# numba JIT recursion (the 2500-candle profile had _adx_and_atr +
# _di_lines at ~82s of a ~100s run: two full window walks per candle,
# 12M scalar coercions). These tests pin the one contract that makes
# the rewrite safe: the kernels produce the ORIGINAL loop's numbers
# element-for-element.
# ---------------------------------------------------------------


def _reference_wilder(values, period):
    """The original loop implementation, verbatim."""
    if len(values) < period:
        return None
    result = [sum(values[:period]) / period]
    for value in values[period:]:
        result.append((result[-1] * (period - 1) + value) / period)
    return result


def _random_candles(n, seed=42, base=64000.0):
    import numpy as np

    rng = np.random.default_rng(seed)
    price = base
    candles = []
    for i in range(n):
        openp = price
        close = price + rng.normal(0, 30)
        high = max(openp, close) + abs(rng.normal(0, 10))
        low = min(openp, close) - abs(rng.normal(0, 10))
        candles.append(
            {
                "time": 1800000000 + i * 60,
                "open": openp,
                "high": high,
                "low": low,
                "close": close,
                "volume": 100.0,
            }
        )
        price = close
    return candles


def test_wilder_smoothing_matches_original_loop():
    candles = _random_candles(300)
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    closes = [c["close"] for c in candles]
    trs = [
        max(
            highs[i] - lows[i],
            abs(highs[i] - closes[i - 1]),
            abs(lows[i] - closes[i - 1]),
        )
        for i in range(1, len(candles))
    ]
    reference = _reference_wilder(trs, 14)
    result = _wilders_smoothing(trs, 14)
    assert isinstance(result, list)
    assert len(result) == len(reference)
    for a, b in zip(reference, result):
        assert abs(a - b) < 1e-9


def test_wilder_components_match_original_adx_pipeline():
    """ADX/ATR/DI from the shared numpy kernel must equal the original
    two-pass loop pipeline on random candles."""
    candles = _random_candles(400, seed=7)

    # Original pipeline, verbatim: DM/TR lists -> Wilder smoothings ->
    # DX -> ADX.
    highs = [c["high"] for c in candles]
    lows = [c["low"] for c in candles]
    closes = [c["close"] for c in candles]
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
    atr_series = _reference_wilder(trs, 14)
    plus = _reference_wilder(plus_dm, 14)
    minus = _reference_wilder(minus_dm, 14)
    dx = []
    for i, (p_raw, m_raw) in enumerate(zip(plus, minus)):
        denom = p_raw + m_raw
        if denom <= 0:
            dx.append(0.0)
        else:
            pdi = 100.0 * p_raw / atr_series[i]
            mdi = 100.0 * m_raw / atr_series[i]
            dx.append(100.0 * abs(pdi - mdi) / (pdi + mdi))
    adx_series = _reference_wilder(dx, 14)

    components = _wilder_components(candles)
    assert components is not None
    assert abs(components["adx"] - adx_series[-1]) < 1e-9
    assert abs(components["atr"] - atr_series[-1]) < 1e-9
    assert abs(
        components["plus_di"] - 100.0 * plus[-1] / atr_series[-1]
    ) < 1e-9
    assert abs(
        components["minus_di"] - 100.0 * minus[-1] / atr_series[-1]
    ) < 1e-9


def test_ema_kernel_matches_original_loop():
    candles = _random_candles(120, seed=11)
    closes = [c["close"] for c in candles]
    k = 2.0 / 21
    ema = sum(closes[:20]) / 20
    for close in closes[20:]:
        ema = close * k + ema * (1 - k)
    assert abs(_ema(candles, 20) - ema) < 1e-9


def test_adx_evaluate_creates_no_jit_dispatchers():
    """Regression: numba's per-decision typing storm retained ~1.2 GB
    over a 93k-candle run (2026-09-24 — the round died at 1.77 GB), so
    evaluating the strategy must not build new JIT dispatchers."""
    pytest.importorskip("numba")
    import numba  # noqa: F401 - force the typing layer to be resident

    def dispatchers():
        return sum(
            1 for obj in gc.get_objects() if type(obj).__name__ == "CPUDispatcher"
        )

    candles = _random_candles(320, seed=17)
    before = dispatchers()
    for _ in range(5):
        _wilder_components(candles)
        _ema(candles, 20)
    assert dispatchers() <= before


def test_wilder_components_none_paths():
    # Missing fields -> None components (defensive contract preserved).
    assert _wilder_components([{"high": 1.0}]) is None
    # Too-short window -> None.
    assert _wilder_components(_random_candles(10, seed=3)) is None
