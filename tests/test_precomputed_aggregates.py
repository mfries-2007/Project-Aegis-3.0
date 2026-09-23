"""Precomputed-aggregate threading (2026-09-23 speed pass).

The backtest engine builds 5m/15m aggregates per candle for its HTF
summaries and now hands them to the decision layer so scalp/swing
geometry stops re-bucketing the 1m window. The contract being pinned:

1. engine-style bucketing == scalp's own aggregate (same merge
   semantics: epoch-aligned buckets, partial trailing bucket kept);
2. scalp_levels/swing_levels return identical values through the
   precomputed path and the re-bucketing path.
"""

import random

from decision.risk.scalp_geometry import (
    atr_5m,
    aggregate_5m_candles,
    scalp_levels,
)
from decision.risk.swing_geometry import atr_15m, swing_levels


def _candles(n, seed=7):
    rng = random.Random(seed)
    # Chronological 1m candles starting on a bucket boundary.
    t0 = 1_700_000_000 - (1_700_000_000 % 300)
    out = []
    price = 64000.0
    for i in range(n):
        price += rng.uniform(-12.0, 12.0)
        out.append({
            "time": t0 + i * 60,
            "open": price,
            "high": price + rng.uniform(0.5, 9.0),
            "low": price - rng.uniform(0.5, 9.0),
            "close": price + rng.uniform(-3.0, 3.0),
            "volume": rng.uniform(1.0, 50.0),
        })
    return out


def _engine_style_aggregate(candles, minutes):
    """Mirror of BacktestEngine._build_agg_tables bucket semantics
    (epoch-aligned, opens from first member, close from last)."""
    interval = minutes * 60
    buckets = {}
    for c in candles:
        key = int(c["time"]) // interval
        b = buckets.get(key)
        if b is None:
            buckets[key] = {
                "time": key * interval,
                "open": c["open"],
                "high": c["high"],
                "low": c["low"],
                "close": c["close"],
                "volume": c.get("volume", 0) or 0,
            }
            continue
        b["high"] = max(b["high"], c["high"])
        b["low"] = min(b["low"], c["low"])
        b["close"] = c["close"]
        b["volume"] = b["volume"] + (c.get("volume", 0) or 0)
    return [buckets[k] for k in sorted(buckets)]


def test_engine_style_bucketing_matches_scalp_aggregate():
    candles = _candles(300)
    mine = _engine_style_aggregate(candles, 5)
    theirs = aggregate_5m_candles(candles)
    assert len(mine) == len(theirs)
    for a, b in zip(mine, theirs):
        for field in ("time", "open", "high", "low", "close", "volume"):
            assert abs(a[field] - b[field]) < 1e-9, field


def test_scalp_levels_identical_through_precomputed_path():
    candles = _candles(400, seed=11)
    precomputed = _engine_style_aggregate(candles, 5)
    for side in ("BUY", "SELL"):
        direct = scalp_levels(side, 64000.0, candles)
        threaded = scalp_levels(
            side, 64000.0, candles, precomputed_5m=precomputed
        )
        assert direct == threaded


def test_swing_levels_identical_through_precomputed_path():
    candles = _candles(1200, seed=13)
    precomputed = _engine_style_aggregate(candles, 15)
    for side in ("BUY", "SELL"):
        direct = swing_levels(side, 64000.0, candles)
        threaded = swing_levels(
            side, 64000.0, candles, precomputed_15m=precomputed
        )
        assert direct == threaded


def test_none_safety_preserved():
    # Too-short windows: both paths return (None, None, None) / None.
    candles = _candles(40)
    assert atr_5m(candles) is None
    assert atr_5m(candles, precomputed=[]) is None
    assert atr_15m(candles) is None
    assert scalp_levels("BUY", 1.0, candles) == (None, None, None)
    assert swing_levels("BUY", 1.0, candles) == (None, None, None)
