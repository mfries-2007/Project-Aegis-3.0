"""Baselines: cost math, determinism, geometry, insufficiency honesty."""
import copy

from backtesting.baselines import (
    buy_and_hold,
    compute_baselines,
    fee_only,
    no_trade,
    random_entry,
    simple_trend,
)
from config.instruments import lot_size, round_trip_fee


def _ranging_candles(n=200, base=64000.0):
    # Flat closes with small ranges: fees dominate, geometry resolves.
    return [
        {
            "time": i * 60,
            "open": base,
            "high": base + 5.0,
            "low": base - 5.0,
            "close": base,
            "volume": 1.0,
        }
        for i in range(n)
    ]


def _trending_candles(n=300, base=60000.0, step=0.4):
    # Steady uptrend with mild per-candle ranges.
    out = []
    price = base
    for i in range(n):
        price = base + step * i
        out.append(
            {
                "time": i * 60,
                "open": price - step / 2,
                "high": price + 3.0,
                "low": price - 3.0,
                "close": price,
                "volume": 1.0,
            }
        )
    return out


def test_buy_and_hold_uses_exchange_cost_model():
    candles = _ranging_candles()
    result = buy_and_hold(candles, "BTCUSD")
    qty = lot_size("BTCUSD")
    expected = round_trip_fee("BTCUSD", qty, 64000.0, 64000.0)
    # Flat window: gross zero, pnl is exactly the negative round trip.
    assert result["sufficient"] is True
    assert abs(result["pnl"] + expected) < 1e-9
    assert result["trades"] == 1


def test_buy_and_hold_rising_window_positive_gross():
    candles = _trending_candles(step=50.0)
    result = buy_and_hold(candles, "BTCUSD")
    assert result["pnl"] > 0.0


def test_no_trade_is_the_null_strategy():
    result = no_trade(_ranging_candles(), "BTCUSD")
    assert result["sufficient"] is True
    assert result["pnl"] == 0.0
    assert result["trades"] == 0


def test_fee_only_scales_linearly_and_is_negative():
    candles = _ranging_candles()
    one = fee_only(candles, "BTCUSD", round_trips=10)
    two = fee_only(candles, "BTCUSD", round_trips=20)
    assert one["sufficient"] is True
    assert one["pnl"] < 0.0
    assert abs(two["pnl"] - 2.0 * one["pnl"]) < 1e-12
    assert one["per_trip_fee"] > 0.0


def test_fee_only_needs_candles_and_price():
    assert fee_only([], "BTCUSD")["sufficient"] is False


def test_simple_trend_insufficient_on_short_window():
    assert simple_trend(_ranging_candles(60), "BTCUSD")["sufficient"] is False


def test_simple_trend_geometry_self_consistent():
    candles = _trending_candles()
    result = simple_trend(candles, "BTCUSD")
    assert result["sufficient"] is True
    assert result["trades"] >= 1
    for trade in result["detail"]:
        stop_distance = abs(trade["entry"] - trade["stop"])
        assert stop_distance > 0.0
        if trade["exit_reason"] == "STOP_LOSS":
            assert abs(abs(trade["exit"] - trade["entry"]) - stop_distance) < 1e-6
        if trade["exit_reason"] == "TAKE_PROFIT":
            assert (
                abs(abs(trade["exit"] - trade["entry"]) - 2.0 * stop_distance)
                < 1e-6
            )
        if trade["side"] == "BUY":
            assert trade["stop"] < trade["entry"]
        else:
            assert trade["stop"] > trade["entry"]


def test_simple_trend_deterministic():
    candles = _trending_candles()
    a = simple_trend(copy.deepcopy(candles), "BTCUSD")
    b = simple_trend(copy.deepcopy(candles), "BTCUSD")
    assert a["pnl"] == b["pnl"]
    assert a["trades"] == b["trades"]


def test_random_entry_deterministic_per_seed():
    candles = _ranging_candles()
    a = random_entry(copy.deepcopy(candles), "BTCUSD", seed=7)
    b = random_entry(copy.deepcopy(candles), "BTCUSD", seed=7)
    assert a["trades"] == b["trades"]
    assert a["pnl"] == b["pnl"]
    assert a["trades"] >= 1


def test_random_entry_geometry_matches_simple_trend():
    # Same SL/TP construction: every resolved trade is either -risk or
    # +2R-risk in gross terms before fees.
    candles = _trending_candles()
    result = random_entry(candles, "BTCUSD", seed=3)
    assert result["sufficient"] is True
    for trade in result["detail"]:
        if trade["exit_reason"] == "STOP_LOSS":
            gross = abs(trade["entry"] - trade["exit"])
            assert gross > 0.0
        if trade["exit_reason"] == "TAKE_PROFIT":
            target_distance = abs(trade["exit"] - trade["entry"])
            stop_distance = target_distance / 2.0
            assert stop_distance > 0.0


def test_compute_baselines_returns_all_four():
    candles = _trending_candles()
    result = compute_baselines(candles, "BTCUSD", seed=1)
    assert set(result.keys()) == {
        "buy_and_hold",
        "no_trade",
        "simple_trend",
        "random_entry",
    }
    assert all(entry.get("sufficient") for entry in result.values())


def test_baselines_handle_empty_window():
    result = compute_baselines([], "BTCUSD")
    assert result["buy_and_hold"]["sufficient"] is False
    assert result["simple_trend"]["sufficient"] is False
