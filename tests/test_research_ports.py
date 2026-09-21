"""The two research-candidate ports: Squeeze Breakout + ADX Pullback.

Fixtures are hand-built payload dicts matching the real analyze() shape
(same pattern as tests/test_ported_strategies.py).
"""
import pytest

from strategy.adx_pullback import (
    ADXPullbackStrategy,
    _adx_and_atr,
    _di_lines,
    _ema,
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
