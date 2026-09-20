"""Scalp 5m mini-swing geometry (docs/SCALP_FEE_REDESIGN.md).

Locks in: 5m aggregation, 2.2 x ATR(5m) stop anchor, 3R target, and the
short-window fallback to the 1m adaptive path.
"""

import pytest

from decision.risk.scalp_geometry import (
    SCALP_STOP_ATR_MULT,
    SCALP_TP_R,
    aggregate_5m_candles,
    atr_5m,
    scalp_levels,
    scalp_stop_loss,
    scalp_take_profit,
)
from indicators.atr import atr


def _minute(index, base=100.0, spread=1.0):
    """Deterministic 1m candle at epoch minute ``index``."""
    time = index * 60
    return {
        "time": time,
        "open": base + spread * (index % 2),
        "high": base + spread * (index % 2) + spread,
        "low": base + spread * (index % 2) - spread,
        "close": base + spread * ((index + 1) % 2),
        "volume": 10.0 + index,
    }


# ---------------------------------------------------------------
# 5m aggregation
# ---------------------------------------------------------------


def test_aggregate_merges_five_candles_into_one_bucket():
    candles = [_minute(i) for i in range(10)]
    buckets = aggregate_5m_candles(candles)

    assert len(buckets) == 2
    first, second = buckets

    assert first["time"] == 0
    assert first["open"] == candles[0]["open"]
    assert first["close"] == candles[4]["close"]
    assert first["high"] == max(c["high"] for c in candles[:5])
    assert first["low"] == min(c["low"] for c in candles[:5])
    assert first["volume"] == sum(c["volume"] for c in candles[:5])

    assert second["time"] == 300
    assert second["open"] == candles[5]["open"]
    assert second["close"] == candles[9]["close"]


def test_aggregate_aligns_on_epoch_boundaries():
    # A window starting mid-bucket still merges into the 0-300 bucket.
    candles = [_minute(i) for i in range(2, 8)]
    buckets = aggregate_5m_candles(candles)
    assert buckets[0]["time"] == 0
    assert buckets[0]["close"] == candles[2]["close"]  # minute 4 ends bucket 0
    assert buckets[1]["time"] == 300


def test_aggregate_tolerates_missing_volume_and_none_entries():
    candles = [_minute(i) for i in range(6)]
    candles.append(None)
    candles.append({"time": 600, "open": 101, "high": 102, "low": 100, "close": 101})
    buckets = aggregate_5m_candles(candles)
    assert len(buckets) == 3
    assert buckets[2]["volume"] == 0  # no volume key -> 0, never crashes


# ---------------------------------------------------------------
# ATR + level math
# ---------------------------------------------------------------


def test_atr_5m_matches_direct_atr_on_aggregate():
    candles = [_minute(i) for i in range(100)]
    buckets = aggregate_5m_candles(candles)
    assert atr_5m(candles) == atr(buckets, 14)


def test_scalp_levels_are_2_2atr5m_stop_and_3r_target():
    candles = [_minute(i) for i in range(100)]
    value = atr_5m(candles)
    entry = 105.0

    stop, take_profit, returned_atr = scalp_levels("BUY", entry, candles)

    assert returned_atr == value
    assert stop == entry - value * SCALP_STOP_ATR_MULT
    assert take_profit == entry + (entry - stop) * SCALP_TP_R

    sell_stop, sell_tp, _ = scalp_levels("SELL", entry, candles)
    assert sell_stop == entry + value * SCALP_STOP_ATR_MULT
    assert sell_tp == entry - (sell_stop - entry) * SCALP_TP_R


def test_scalp_stop_and_target_functions_standalone():
    assert scalp_stop_loss("BUY", 100.0, 2.0) == pytest.approx(95.6)
    assert scalp_stop_loss("SELL", 100.0, 2.0) == pytest.approx(104.4)
    assert scalp_stop_loss("BUY", 100.0, None) is None

    assert scalp_take_profit("BUY", 100.0, 95.6) == pytest.approx(
        100.0 + 4.4 * SCALP_TP_R
    )
    assert scalp_take_profit("SELL", 100.0, 104.4) == pytest.approx(
        100.0 - 4.4 * SCALP_TP_R
    )
    assert scalp_take_profit("BUY", 100.0, None) is None


def test_scalp_levels_fall_back_to_none_on_short_window():
    # 69 one-minute candles = 14 buckets — one short of ATR14 on 5m.
    candles = [_minute(i) for i in range(69)]
    assert scalp_levels("BUY", 100.0, candles) == (None, None, None)

    # Minute 70 opens the 15th bucket; ATR14 becomes available.
    candles.append(_minute(70))
    stop, take_profit, value = scalp_levels("BUY", 100.0, candles)
    assert stop is not None and take_profit is not None and value is not None


def test_scalp_geometry_clears_the_fee_wall():
    """The redesign's whole point: the round-trip fee (0.118% of
    notional) must be well under the stop distance, and under 25% of
    the 3R target, at representative crypto volatility (ETH 5m ATR
    ~0.2% of price)."""
    entry = 2455.0
    atr_value = entry * 0.002  # 0.2% 5m ATR
    stop = scalp_stop_loss("BUY", entry, atr_value)
    target = scalp_take_profit("BUY", entry, stop)

    stop_pct = (entry - stop) / entry
    target_pct = (target - entry) / entry
    fee_pct = 0.00118

    assert stop_pct > 2 * fee_pct
    assert fee_pct / target_pct < 0.25
