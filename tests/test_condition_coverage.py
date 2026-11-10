"""Condition coverage: mapping, and the vectorised indicator contract."""

import math

from tools.condition_coverage import (
    CONDITIONS,
    assign_conditions,
    vectorised_indicators,
)


def test_every_engine_regime_maps_to_one_of_the_six_conditions():
    rows = [
        {"regime": "TRENDING_BULL", "atr_pct": 0.01},
        {"regime": "TRENDING_BEAR", "atr_pct": 0.02},
        {"regime": "RANGING", "atr_pct": 0.03},
        {"regime": "RANGING", "atr_pct": 0.04},
        {"regime": "VOLATILE", "atr_pct": 0.05},
        {"regime": "UNKNOWN", "atr_pct": 0.06},
    ]
    mapped = assign_conditions(rows)
    names = [r["condition"] for r in mapped]
    assert names == [
        "TRENDING_BULL",
        "TRENDING_BEAR",
        "RANGING_LOW_VOL",
        "RANGING_HIGH_VOL",
        "VOLATILE",
        "TRANSITION",
    ]
    assert set(names) == set(CONDITIONS)


def test_ranging_split_is_by_relative_volatility_not_absolute_atr():
    # Same regime, different ATR%: the split must separate them, because
    # the engine's own ATR thresholds are absolute and timeframe-bound.
    rows = [
        {"regime": "RANGING", "atr_pct": 0.001},
        {"regime": "RANGING", "atr_pct": 0.002},
        {"regime": "RANGING", "atr_pct": 0.010},
        {"regime": "RANGING", "atr_pct": 0.020},
    ]
    mapped = assign_conditions(rows)
    assert [r["condition"] for r in mapped] == [
        "RANGING_LOW_VOL",
        "RANGING_LOW_VOL",
        "RANGING_HIGH_VOL",
        "RANGING_HIGH_VOL",
    ]


def test_vectorised_indicators_return_one_finite_value_per_bar():
    candles = []
    price = 100.0
    for i in range(300):
        price += math.sin(i / 7.0) * 0.5
        candles.append(
            {
                "time": 1_700_000_000 + i * 60,
                "open": price - 0.2,
                "high": price + 0.6,
                "low": price - 0.7,
                "close": price,
                "volume": 10.0 + i % 5,
            }
        )
    ema20, ema50, atr, adx = vectorised_indicators(candles)
    for series in (ema20, ema50, atr, adx):
        assert len(series) == len(candles)
        assert math.isfinite(float(series[-1]))
