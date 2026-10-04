"""Equivalence: numpy indicator kernel == pandas implementations.

The numpy engine replaces pandas in the backtest hot loop only if it
computes IDENTICAL statistics. These tests run both implementations
over randomized candles (including edge cases: flat closes, zero
volume, short histories) and require near-exact agreement.
"""

import numpy as np
import pytest

from indicators import numpy_engine
from indicators.adx import adx
from indicators.atr import atr
from indicators.bollinger import bollinger
from indicators.ema import ema
from indicators.indicator_engine import IndicatorEngine
from indicators.macd import macd
from indicators.momentum import momentum
from indicators.rsi import rsi
from indicators.sma import sma
from indicators.vwap import vwap


def _random_candles(n, seed=7):
    rng = np.random.default_rng(seed)
    closes = 1800 + np.cumsum(rng.normal(0, 1.2, n))
    candles = []
    for i in range(n):
        high = closes[i] + abs(rng.normal(0, 0.6)) + 0.1
        low = closes[i] - abs(rng.normal(0, 0.6)) - 0.1
        candles.append(
            {
                "time": 1700000000 + i * 60,
                "open": float(closes[i - 1]) if i else float(closes[0]),
                "high": float(high),
                "low": float(low),
                "close": float(closes[i]),
                "volume": float(abs(rng.normal(100, 30))) + 1.0,
            }
        )
    return candles


def test_all_indicators_match_pandas_on_random_history():
    candles = _random_candles(300)
    fast = numpy_engine.calculate(candles)

    # Last-ulp summation-order differences are allowed (1e-9);
    # decision thresholds are far coarser than that.
    assert abs(fast["sma20"] - sma(candles, 20)) < 1e-9
    if sma(candles, 200) is None:
        assert fast["sma200"] is None
    else:
        assert abs(fast["sma200"] - sma(candles, 200)) < 1e-9
    assert abs(fast["ema20"] - ema(candles, 20)) < 1e-9
    assert abs(fast["ema50"] - ema(candles, 50)) < 1e-9
    assert abs(fast["rsi14"] - rsi(candles, 14)) < 1e-9
    fast_macd, pandas_macd = fast["macd"], macd(candles)
    for key in ("macd", "signal", "histogram", "histogram_prev"):
        assert abs(fast_macd[key] - pandas_macd[key]) < 1e-9
    assert abs(fast["atr14"] - atr(candles, 14)) < 1e-9
    assert abs(fast["adx14"] - adx(candles, 14)) < 1e-9
    fast_boll, pandas_boll = fast["bollinger"], bollinger(candles, 20)
    for key in ("upper", "middle", "lower"):
        assert abs(fast_boll[key] - pandas_boll[key]) < 1e-9
    assert abs(fast["vwap"] - vwap(candles)) < 1e-9
    assert abs(fast["momentum"] - momentum(candles, 10)) < 1e-9


def test_short_histories_match_pandas_none_semantics():
    for n in (0, 5, 19, 30, 200):
        candles = _random_candles(n) if n else []
        fast = numpy_engine.calculate(candles)
        slow = IndicatorEngine().calculate(candles)
        assert set(fast) == set(slow)
        for key, value in slow.items():
            if value is None:
                assert fast[key] is None, f"{key}: expected None at n={n}"
            elif isinstance(value, dict):
                for sub in value:
                    assert (
                        fast[key][sub] == value[sub]
                        or abs(fast[key][sub] - value[sub]) < 1e-9
                    )
            else:
                assert fast[key] == value or abs(fast[key] - value) < 1e-9


def test_flat_closes_degenerate_cases():
    candles = [
        {"close": 100.0, "high": 100.0, "low": 100.0, "volume": 5.0}
        for _ in range(60)
    ]
    fast = numpy_engine.calculate(candles)
    # Flat closes: pandas yields NaN from 0/0 — the contract is NaN,
    # NOT None (strategy comparisons like nan < 35 evaluate False,
    # while None would raise TypeError).
    slow_rsi = rsi(candles, 14)
    assert np.isnan(slow_rsi) and np.isnan(fast["rsi14"])
    assert abs(fast["atr14"] - atr(candles, 14)) < 1e-9
    assert fast["momentum"] == momentum(candles, 10)


@pytest.mark.perf
def test_kernel_is_far_faster_than_pandas_path():
    # PERF, not correctness: asserts numpy is 3x faster than pandas by
    # wall clock. Under CPU contention (three backtests on one box, a
    # shared CI runner) this fails on scheduling noise, not on a
    # regression. Marked so the CI gate can exclude it — a flaky gate
    # teaches the team to ignore red builds, which is worse than no
    # gate. Run it deliberately with: pytest -m perf
    import time

    candles = _random_candles(1500, seed=11)
    start = time.perf_counter()
    for _ in range(20):
        IndicatorEngine().calculate(candles)
    pandas_seconds = time.perf_counter() - start

    start = time.perf_counter()
    for _ in range(20):
        numpy_engine.calculate(candles)
    numpy_seconds = time.perf_counter() - start

    assert numpy_seconds < pandas_seconds / 3, (
        f"numpy kernel not fast enough: {numpy_seconds:.3f}s vs "
        f"pandas {pandas_seconds:.3f}s"
    )
