"""Series engine equivalence: full-run arrays must equal the
per-window kernel (numpy_engine.calculate on the trailing window) at
every candle position — same values, same None/NaN warm-up contract.

Random-walk candles exercise flat closes (NaN RSI), gaps in warm-up
windows, and high/low asymmetry.
"""

import numpy as np
import pytest

from indicators.numpy_engine import calculate as window_calculate
from indicators.series_engine import SeriesCalculator

LOOKBACK = 1500


def _synth_candles(n, seed=7):
    rng = np.random.default_rng(seed)
    price = 100.0
    candles = []
    for _ in range(n):
        drift = rng.normal(0, 0.4)
        openp = price
        close = max(0.01, price + drift)
        high = max(openp, close) + abs(rng.normal(0, 0.2))
        low = min(openp, close) - abs(rng.normal(0, 0.2))
        candles.append(
            {
                "time": 1000 + len(candles) * 60,
                "open": round(openp, 6),
                "high": round(high, 6),
                "low": round(low, 6),
                "close": round(close, 6),
                "volume": round(abs(rng.normal(10, 3)), 6),
            }
        )
        price = close
    return candles


def _assert_same(a, b, where):
    """Same keys, None where None, numbers close, NaN == NaN.
    Dicts (bollinger, macd) recurse; leaves compare numerically."""
    if isinstance(a, dict) and isinstance(b, dict):
        assert set(a) == set(b), where
        for key in a:
            _assert_same(a[key], b[key], (where, key))
        return
    if a is None or b is None:
        assert a is None and b is None, (where, a, b)
        return
    if (
        isinstance(a, float)
        and isinstance(b, float)
        and np.isnan(a)
        and np.isnan(b)
    ):
        return
    assert a == pytest.approx(b, rel=1e-9, abs=1e-12), (
        where,
        a,
        b,
    )


def test_series_matches_window_kernel_random_indices():
    candles = _synth_candles(400)
    series = SeriesCalculator(candles, LOOKBACK)
    # Sample: warm-up start, warm-up interior, saturation, tail.
    for i in [0, 3, 10, 19, 20, 33, 34, 49, 50, 199, 200, 275, 399]:
        window = candles[: i + 1]
        _assert_same(
            series.at(i),
            window_calculate(window),
            f"index {i}",
        )


def test_series_matches_window_kernel_after_saturation():
    """Past LOOKBACK the window slides: series(i) must equal the
    kernel on candles[i+1-LOOKBACK : i+1]."""
    candles = _synth_candles(LOOKBACK + 120, seed=11)
    series = SeriesCalculator(candles, LOOKBACK)
    for i in [LOOKBACK, LOOKBACK + 1, LOOKBACK + 40, len(candles) - 1]:
        start = max(0, i + 1 - LOOKBACK)
        _assert_same(
            series.at(i),
            window_calculate(candles[start : i + 1]),
            f"index {i}",
        )


def test_series_flat_close_rsi_is_nan_like_pandas():
    candles = _synth_candles(60, seed=3)
    for c in candles[20:]:
        c["close"] = c["open"] = c["high"] = c["low"] = 100.0
    series = SeriesCalculator(candles, LOOKBACK)
    value = series.at(59)["rsi14"]
    assert value is not None and np.isnan(value)
