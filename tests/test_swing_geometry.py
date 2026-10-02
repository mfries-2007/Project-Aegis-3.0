"""Swing 15m geometry: bucket alignment, fallback, SL/TP sides."""
from decision.risk.swing_geometry import (
    MIN_VIABLE_STOP_FRACTION,
    SWING_STOP_ATR_MULT,
    SWING_TP_R,
    aggregate_15m_candles,
    atr_15m,
    swing_levels,
)


def _candles(minutes, base=64000.0, start=0):
    return [
        {
            "time": (start + i) * 60,
            "open": base,
            "high": base + 10.0,
            "low": base - 10.0,
            "close": base,
            "volume": 1.0,
        }
        for i in range(minutes)
    ]


def test_aggregate_aligns_on_900s_boundaries():
    candles = _candles(30, start=7)  # offset start so buckets straddle
    buckets = aggregate_15m_candles(candles)
    assert all(b["time"] % 900 == 0 for b in buckets)
    # 30 minutes crossing at most 2-3 boundaries
    assert 2 <= len(buckets) <= 3
    # OHLC merge is honest: high is max, low is min, close is last
    assert buckets[0]["high"] == 64010.0
    assert buckets[0]["low"] == 63990.0


def test_atr_15m_none_when_window_too_short():
    assert atr_15m(_candles(14 * 15)) is None
    assert atr_15m([]) is None
    assert atr_15m(None) is None


def test_atr_15m_value_when_window_sufficient():
    assert atr_15m(_candles(20 * 15)) is not None


def test_swing_levels_geometry():
    sl, tp, atr_value = swing_levels("BUY", 64000.0, _candles(20 * 15))
    assert sl is not None and tp is not None
    assert sl < 64000.0 < tp
    risk = 64000.0 - sl
    # Viability clamp (round-8 autopsy): the stop is the WIDER of the
    # ATR distance and the fee-wall floor — never below the floor.
    expected = max(SWING_STOP_ATR_MULT * atr_value,
                   64000.0 * MIN_VIABLE_STOP_FRACTION)
    assert abs(risk - expected) < 1e-9
    assert abs((tp - 64000.0) - SWING_TP_R * risk) < 1e-9

    sl, tp, _ = swing_levels("SELL", 64000.0, _candles(20 * 15))
    assert tp < 64000.0 < sl


def test_swing_stop_never_below_fee_wall():
    """Round-8 regression: quiet regimes shrank the 15m-ATR stop below
    the 0.47% fee wall and the decision layer refused the geometry its
    own fallback produced (487/952 fires). The clamp keeps every
    candidate viable by construction."""
    sl, tp, _ = swing_levels("BUY", 64000.0, _candles(20 * 15))
    risk = 64000.0 - sl
    assert risk >= 64000.0 * MIN_VIABLE_STOP_FRACTION - 1e-9


def test_swing_levels_fallback_tuple_when_short():
    assert swing_levels("BUY", 64000.0, _candles(10)) == (None, None, None)
