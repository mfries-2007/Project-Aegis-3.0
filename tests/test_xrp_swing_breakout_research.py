from datetime import datetime, timezone

import pytest

from backtesting.cost_model import CostModel, TAKER
from tools.xrp_swing_breakout_research import (
    aggregate_complete_utc_days,
    simulate,
    wilder_atr,
)


def _hourly(start_day, days, close_fn=None):
    rows = []
    start = int(datetime(start_day.year, start_day.month, start_day.day, tzinfo=timezone.utc).timestamp())
    for day in range(days):
        base = 100.0 + day * 0.1
        close = close_fn(day, base) if close_fn else base
        for hour in range(24):
            price = base + (close - base) * (hour + 1) / 24.0
            rows.append({
                "time": start + day * 86400 + hour * 3600,
                "open": price,
                "high": price + 0.5,
                "low": price - 0.5,
                "close": price,
            })
    return rows


def test_aggregates_only_complete_utc_days():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = _hourly(start, 3)
    bars = bars[5:-7]
    daily = aggregate_complete_utc_days(bars)
    assert [bar["time"] for bar in daily] == [int(start.timestamp()) + 86400]
    assert daily[0]["hourly_candles"] == 24


def test_rejects_hourly_gap_and_invalid_ohlc():
    bars = _hourly(datetime(2026, 1, 1, tzinfo=timezone.utc), 2)
    with pytest.raises(ValueError, match="gap or duplicate"):
        aggregate_complete_utc_days(bars[:8] + bars[9:])
    bars[0]["high"] = 1.0
    with pytest.raises(ValueError, match="inconsistent OHLC"):
        aggregate_complete_utc_days(bars)


def test_wilder_atr_uses_prior_ranges_and_returns_aligned_values():
    bars = [
        {"high": 11.0, "low": 9.0, "close": 10.0},
        {"high": 13.0, "low": 10.0, "close": 12.0},
        {"high": 14.0, "low": 12.0, "close": 13.0},
    ]
    values = wilder_atr(bars, period=2)
    assert values[0] is None
    assert values[1] == pytest.approx(2.5)
    assert values[2] == pytest.approx(2.25)


def test_breakout_enters_next_day_and_reports_costs_without_leverage():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = []
    for index in range(35):
        close = 100.0
        high = 101.0
        low = 99.0
        open_price = 100.0
        if index == 20:
            close, high = 102.0, 102.0
        if index == 21:
            open_price, close, high, low = 102.0, 102.5, 103.0, 101.5
        bars.append({"time": int(start.timestamp()) + index * 86400,
                     "open": open_price, "high": high, "low": low, "close": close})
    result = simulate(
        bars,
        cost_model=CostModel(entry_leg=TAKER, exit_leg=TAKER, symbol="XRPUSD", mode="SWING"),
        starting_balance=1000.0,
        slippage_bps_per_side=5.0,
    )
    assert result["trade_count"] >= 1
    trade = result["trades"][0]
    assert trade["opened_at"] == bars[21]["time"]
    assert trade["entry_fill"] > trade["raw_entry"]
    assert trade["fees"] > 0
    assert trade["assumed_slippage_cost"] > 0
    assert trade["notional_at_entry"] <= trade["equity_before"]
    assert result["funding_status"].startswith("EXCLUDED")
    assert len(result["chronological_entry_cohorts"]) == 3


def test_stop_gap_takes_priority_over_scheduled_channel_exit():
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    bars = []
    for index in range(24):
        row = {"time": int(start.timestamp()) + index * 86400,
               "open": 100.0, "high": 101.0, "low": 99.0, "close": 100.0}
        if index == 20:
            row.update({"close": 102.0, "high": 102.0})
        if index == 21:
            row.update({"open": 102.0, "high": 102.5, "low": 98.4, "close": 98.5})
        if index == 22:
            row.update({"open": 96.0, "high": 97.0, "low": 95.0, "close": 96.0})
        bars.append(row)
    result = simulate(
        bars,
        cost_model=CostModel(entry_leg=TAKER, exit_leg=TAKER, symbol="XRPUSD", mode="SWING"),
        starting_balance=1000.0,
        slippage_bps_per_side=5.0,
    )
    trade = result["trades"][0]
    assert trade["exit_reason"] == "STOP_GAP"
    assert trade["raw_exit"] == 96.0
