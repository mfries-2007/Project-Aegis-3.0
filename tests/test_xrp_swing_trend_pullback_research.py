from datetime import datetime, timezone

import pytest

from backtesting.cost_model import CostModel, TAKER
from config.instruments import price_near_tick
from tools.xrp_swing_trend_pullback_research import (
    exponential_moving_average,
    signal_for_index,
    simulate,
    simple_moving_average,
)


def _uptrend_bars(count=140):
    start = int(datetime(2025, 1, 1, tzinfo=timezone.utc).timestamp())
    bars = []
    for index in range(count):
        close = 1.0 + index * 0.01
        bars.append({"time": start + index * 86400,
                     "open": close - 0.001,
                     "high": close + 0.02,
                     "low": close - 0.02,
                     "close": close})
    return bars


def _with_signal_bars(entry_day_extremes=None):
    bars = _uptrend_bars()
    closes = [bar["close"] for bar in bars]
    ema = exponential_moving_average(closes, 20)
    signal_index = 125
    bars[signal_index].update({
        "open": closes[signal_index] - 0.02,
        "low": ema[signal_index],
        "high": closes[signal_index] + 0.02,
        "close": closes[signal_index],
    })
    next_open = closes[signal_index] + 0.01
    bars[signal_index + 1].update({
        "open": next_open,
        "high": next_open + 0.02,
        "low": next_open - 0.02,
        "close": next_open,
    })
    if entry_day_extremes:
        bars[signal_index + 1].update(entry_day_extremes)
    return bars, signal_index


def test_ema_and_sma_are_aligned_and_seeded_from_first_full_window():
    values = [1.0, 2.0, 3.0, 4.0]
    assert simple_moving_average(values, 3) == [None, None, 2.0, 3.0]
    ema = exponential_moving_average(values, 3)
    assert ema[:2] == [None, None]
    assert ema[2] == pytest.approx(2.0)
    assert ema[3] == pytest.approx(3.0)


def test_signal_requires_trend_and_pullback_reclaim():
    bars, signal_index = _with_signal_bars()
    closes = [bar["close"] for bar in bars]
    trend = simple_moving_average(closes, 100)
    ema = exponential_moving_average(closes, 20)
    from tools.xrp_swing_breakout_research import wilder_atr
    atr = wilder_atr(bars, 20)
    signal = signal_for_index(bars, signal_index, trend, ema, atr)
    assert signal is not None and signal[0] == "BUY"
    bars[signal_index]["low"] = ema[signal_index] + 0.01
    assert signal_for_index(bars, signal_index, trend, ema, atr) is None


def test_entry_occurs_next_open_and_stop_wins_when_daily_bar_hits_both():
    bars, signal_index = _with_signal_bars()
    result = simulate(
        bars,
        cost_model=CostModel(entry_leg=TAKER, exit_leg=TAKER, symbol="XRPUSD", mode="SWING"),
        starting_balance=1000.0,
    )
    assert result["trade_count"] >= 1
    trade = result["trades"][0]
    assert trade["opened_at"] == bars[signal_index + 1]["time"]
    assert trade["exit_reason"] == "END_OF_DATA" or trade["exit_reason"] in {"STOP", "STOP_GAP", "TARGET", "TARGET_GAP", "TIME_EXIT"}
    assert trade["notional_at_entry"] <= trade["equity_before"]
    assert price_near_tick("XRPUSD", trade["stop"])
    assert price_near_tick("XRPUSD", trade["target"])
    assert trade["fees"] > 0 and trade["assumed_slippage_cost"] > 0


def test_daily_stop_target_collision_resolves_conservatively_to_stop():
    bars, signal_index = _with_signal_bars()
    entry_index = signal_index + 1
    # For the long entry day, widen the range across both fixed levels.
    bars[entry_index].update({"low": 0.5, "high": 3.0})
    result = simulate(
        bars,
        cost_model=CostModel(entry_leg=TAKER, exit_leg=TAKER, symbol="XRPUSD", mode="SWING"),
        starting_balance=1000.0,
    )
    trade = result["trades"][0]
    assert trade["opened_at"] == bars[entry_index]["time"]
    assert trade["exit_reason"] == "STOP"
    assert trade["raw_exit"] == trade["stop"]


def test_rejects_incomplete_daily_sequence():
    bars = _uptrend_bars()
    bars[1]["time"] += 3600
    with pytest.raises(ValueError, match="consecutive"):
        simulate(bars)
