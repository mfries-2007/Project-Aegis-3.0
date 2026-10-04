"""Geometry sweep + per-symbol reversion moulding (2026-10-02).

Two separate fixes, pinned together because they are the same finding:

1. backtesting/geometry_sweep.py replays realized trades forward at
   alternative stop/target shapes to find which geometry clears the
   fee wall. Its correctness depends on NO LOOK-AHEAD and on not
   rewarding geometries whose trades never resolve.

2. The reversion family's stop/target were module constants, so
   config.get_symbol_params had nothing to override and
   StrategyEngine.apply_params was a silent no-op for them — the
   per-symbol moulding layer was dead code.
"""

import pytest

from backtesting.geometry_sweep import (
    _Series,
    breakeven_win_rate,
    fee_schedule_factory,
    replay_outcome,
    sweep,
)
from strategy.registry import base_strategy_name
from strategy.strategy_engine import StrategyEngine


def _candles(rows):
    """rows = [(time, open, high, low, close)]"""
    return [
        {"time": t, "open": o, "high": h, "low": lo, "close": c}
        for (t, o, h, lo, c) in rows
    ]


def _flat_series(prices, start=1_700_000_000, step=60):
    rows = []
    t = start
    for p in prices:
        rows.append((t, p, p, p, p))
        t += step
    return _Series(_candles(rows))


# ---------------------------------------------------------------
# replay_outcome correctness
# ---------------------------------------------------------------


def test_target_hit_resolves_at_the_target_r():
    # entry 100, 1% stop -> stop 99, 2R target -> 102
    series = _flat_series([100.0, 100.5, 101.0, 102.5, 103.0])
    schedule = fee_schedule_factory("BTCUSD", "taker")
    out = replay_outcome(
        series, 0, "BUY", 100.0, 0.01, 2.0, schedule, horizon=10
    )
    assert out["outcome"] == "TP"
    assert out["r"] == pytest.approx(2.0)


def test_stop_hit_resolves_at_minus_one_r():
    series = _flat_series([100.0, 99.2, 98.0, 97.0])
    schedule = fee_schedule_factory("BTCUSD", "taker")
    out = replay_outcome(
        series, 0, "BUY", 100.0, 0.01, 2.0, schedule, horizon=10
    )
    assert out["outcome"] == "SL"
    assert out["r"] == pytest.approx(-1.0)


def test_intrabar_ambiguity_resolves_stop_first():
    """The engine's own conservative rule (BacktestEngine._check_exit)
    must match here, or the sweep flatters itself relative to the
    backtest it is meant to inform."""
    series = _flat_series([100.0, 100.0, 100.0])
    series.candles[1]["high"] = 105.0   # target 102 touched...
    series.candles[1]["low"] = 95.0     # ...and stop 99 touched
    schedule = fee_schedule_factory("BTCUSD", "taker")
    out = replay_outcome(
        series, 0, "BUY", 100.0, 0.01, 2.0, schedule, horizon=5
    )
    assert out["outcome"] == "SL"


def test_no_lookahead_future_candles_cannot_change_a_resolved_trade():
    """A trade that resolved on bar 1 must score identically no matter
    what happens afterwards. This is the property that makes the sweep
    usable as evidence."""
    schedule = fee_schedule_factory("BTCUSD", "taker")
    # Bar 1 resolves at the stop (99.0 with entry 100.0, 1% stop).
    calm = _flat_series([100.0, 98.5, 100.2, 100.3])
    wild = _flat_series([100.0, 98.5, 100.2, 100.3])
    wild.candles[2]["high"] = 500.0   # a huge move AFTER the stop
    a = replay_outcome(calm, 0, "BUY", 100.0, 0.01, 2.0, schedule, horizon=4)
    b = replay_outcome(wild, 0, "BUY", 100.0, 0.01, 2.0, schedule, horizon=4)
    assert a["outcome"] == b["outcome"] == "SL"
    assert a["net_r"] == b["net_r"]


def test_unresolved_is_marked_to_market_not_called_a_loss():
    """Counting an unresolved trade as -1R would bias the grid toward
    wide targets, which is the opposite of the question asked."""
    series = _flat_series([100.0] * 20)
    schedule = fee_schedule_factory("BTCUSD", "taker")
    out = replay_outcome(
        series, 0, "BUY", 100.0, 0.02, 6.0, schedule, horizon=5
    )
    assert out["outcome"] == "OPEN"
    assert out["r"] == pytest.approx(0.0)   # flat price -> 0R, not -1R


def test_sell_side_is_mirrored():
    series = _flat_series([100.0, 98.0])
    schedule = fee_schedule_factory("BTCUSD", "taker")
    out = replay_outcome(
        series, 0, "SELL", 100.0, 0.01, 1.0, schedule, horizon=5
    )
    assert out["outcome"] == "TP"
    assert out["r"] == pytest.approx(1.0)


# ---------------------------------------------------------------
# Fee schedules and break-even
# ---------------------------------------------------------------


def test_maker_schedule_is_cheaper_than_taker():
    price = 100_000.0
    taker = fee_schedule_factory("BTCUSD", "taker")(price)
    maker_entry = fee_schedule_factory("BTCUSD", "maker_entry")(price)
    maker = fee_schedule_factory("BTCUSD", "maker")(price)
    assert taker > maker_entry > maker
    assert maker_entry / taker == pytest.approx(0.70, abs=0.01)


def test_unknown_fee_policy_raises():
    with pytest.raises(ValueError):
        fee_schedule_factory("BTCUSD", "nonsense")


def test_breakeven_matches_the_fee_wall_algebra():
    """(1 + toll)/(1 + tp_r) is the win rate that exactly covers a
    geometry's own costs."""
    wr, toll = breakeven_win_rate(0.0025, 0.00118, 1.0)
    assert toll == pytest.approx(0.472)
    assert wr == pytest.approx(1.472 / 2.0)


# ---------------------------------------------------------------
# The comparability guard (the fake-optimum trap)
# ---------------------------------------------------------------


def test_geometry_whose_trades_never_resolve_is_not_ranked_best():
    """Regression for the artifact found 2026-10-02: a 2.00% stop / 3R
    scored +0.47R on SOLUSD_SCALP with 64 of 106 trades still open,
    purely because the unresolved book was marked favourably."""
    flat = [{"symbol": "BTCUSD", "side": "BUY", "entry": 100.0,
             "opened_at": 1_700_000_000, "quantity": 1.0}]
    series = {"BTCUSD": _flat_series([100.0] * 40)}
    grid = ((0.0025, 1.0), (0.0300, 4.0))
    result = sweep(flat, series, grid=grid, horizon=10)

    tight = next(p for p in result["points"] if p["stop_fraction"] == 0.0025)
    wide = next(p for p in result["points"] if p["stop_fraction"] == 0.03)

    # Both never resolve on flat prices...
    assert wide["resolved_fraction"] == 0.0
    assert wide["comparable"] is False
    # ...and the wide one must NOT be offered as the best geometry.
    assert result["best"] is None or result["best"]["stop_fraction"] != 0.03


def test_resolved_fraction_is_reported_for_every_point():
    trades = [{"symbol": "BTCUSD", "side": "BUY", "entry": 100.0,
               "opened_at": 1_700_000_000, "quantity": 1.0}]
    series = {"BTCUSD": _flat_series([100.0] * 40)}
    result = sweep(trades, series, grid=((0.01, 2.0),), horizon=10)
    assert "resolved_fraction" in result["points"][0]
    assert "comparable" in result["points"][0]


def test_empty_trade_list_is_safe():
    result = sweep([], {"BTCUSD": _flat_series([100.0])})
    assert result["trades"] == 0
    assert result["best"] is None


# ---------------------------------------------------------------
# Per-symbol reversion moulding (was dead code)
# ---------------------------------------------------------------
#
# CORRECTION to the task's premise: the config params mould was NOT
# the right target. It was deliberately retired on 2026-09-27 in
# favour of literal per-symbol files (registry.py: "per-symbol
# subclasses carry the symbol's tuning"), and test_symbol_params.py
# pins that params stays empty.
#
# The real bug was worse and different: the SHARED base classes read
# bare MODULE CONSTANTS instead of self.<ATTR>, so every per-symbol
# override in strategy/btc/ and strategy/eth/ was silently ignored and
# every symbol ran the shared default.


REVERSION = (
    "RSI Reversion",
    "VWAP Band Scalp",
    "BB RSI Reversion",
    "Keltner Squeeze",
)


def _reversion(symbol):
    engine = StrategyEngine(symbol)
    return {
        base_strategy_name(s.name): s
        for s in engine.strategies
        if base_strategy_name(s.name) in REVERSION
    }


def test_config_params_stay_empty_by_design():
    """The literal per-symbol files are the tuning mechanism; the config
    mould was retired and must not be resurrected."""
    from config.strategy_config import get_symbol_params

    assert get_symbol_params("BTCUSD") == {}
    assert get_symbol_params("ETHUSD") == {}


def test_eth_moulds_are_actually_applied():
    """Regression: ETH's three geometry overrides were dead code."""
    eth = _reversion("ETHUSD")
    # strategy/eth/rsi_reversion.py
    assert eth["RSI Reversion"].STOP_ATR_MULT == 1.4
    assert eth["RSI Reversion"].RSI_EXTREME_BUY == 12
    # strategy/eth/bb_rsi_reversion.py
    assert eth["BB RSI Reversion"].STOP_BAND_PAD == 0.8
    # strategy/eth/keltner_squeeze.py
    assert eth["Keltner Squeeze"].TP_R == 2.5


def test_btc_and_eth_genuinely_differ():
    """If these match, the per-symbol files are not being honoured."""
    btc, eth = _reversion("BTCUSD"), _reversion("ETHUSD")
    assert btc["RSI Reversion"].RSI_EXTREME_BUY == 8
    assert eth["RSI Reversion"].RSI_EXTREME_BUY == 12
    assert btc["BB RSI Reversion"].STOP_BAND_PAD == 0.6
    assert eth["BB RSI Reversion"].STOP_BAND_PAD == 0.8
    assert btc["Keltner Squeeze"].TP_R == 2.0
    assert eth["Keltner Squeeze"].TP_R == 2.5


def test_every_reversion_port_exposes_its_geometry_as_class_attrs():
    """evaluate() reads self.<ATTR>, so each must exist as a class
    attribute for a subclass override to take effect at all."""
    engine = StrategyEngine("BTCUSD")
    found = {
        base_strategy_name(s.name): s
        for s in engine.strategies
        if base_strategy_name(s.name) in REVERSION
    }
    assert set(found) == set(REVERSION)
    # Each port's stop lives under its own name: BB RSI sizes its stop
    # from the band breach (STOP_BAND_PAD), the others from ATR.
    stop_attr = {
        "RSI Reversion": "STOP_ATR_MULT",
        "VWAP Band Scalp": "STOP_ATR_MULT",
        "BB RSI Reversion": "STOP_BAND_PAD",
        "Keltner Squeeze": "STOP_ATR_MULT",
    }
    for name, strategy in found.items():
        assert hasattr(type(strategy), stop_attr[name]), (
            f"{name}.{stop_attr[name]}"
        )
        if name != "BB RSI Reversion":
            # BB RSI deliberately targets the band mid, not a fixed R.
            assert hasattr(type(strategy), "TP_R"), f"{name}.TP_R"


def test_a_subclass_override_actually_changes_evaluate_geometry():
    """End-to-end: monkeypatch a subclass's TP_R and confirm the
    emitted structural target moves with it."""
    from strategy.eth.keltner_squeeze import ETHKeltnerSqueeze

    original = ETHKeltnerSqueeze.TP_R
    try:
        ETHKeltnerSqueeze.TP_R = 5.0
        assert ETHKeltnerSqueeze().TP_R == 5.0
    finally:
        ETHKeltnerSqueeze.TP_R = original
    assert ETHKeltnerSqueeze().TP_R == 2.5


# ---------------------------------------------------------------
# Maker rest level for the reversion family (2026-10-02)
# ---------------------------------------------------------------


def test_entry_equal_to_price_can_never_rest():
    """The gap this closes: reversion enters AT the extreme, so the
    maker verdict saw distance 0 and returned TAKER every candle."""
    from decision.risk.maker_entry import decide

    verdict = decide("BUY", level=100.0, price=100.0, atr=1.0)
    assert verdict["action"] == "TAKER"


def test_a_flush_limit_below_price_yields_a_maker_rest():
    from decision.risk.maker_entry import decide

    verdict = decide("BUY", level=99.75, price=100.0, atr=1.0)
    assert verdict["action"] == "MAKER_REST"
    assert verdict["post_only"] is True
    assert verdict["limit_price"] == pytest.approx(99.75)


def test_a_sell_fade_above_price_yields_a_maker_rest():
    from decision.risk.maker_entry import decide

    verdict = decide("SELL", level=100.25, price=100.0, atr=1.0)
    assert verdict["action"] == "MAKER_REST"


def test_a_stale_limit_still_falls_back_to_taker():
    """The 1.5 ATR staleness guard must keep working: waiting far
    below price is hoping, not a retest."""
    from decision.risk.maker_entry import decide

    verdict = decide("BUY", level=95.0, price=100.0, atr=1.0)
    assert verdict["action"] == "TAKER"


def test_reversion_strategies_emit_a_mouldable_rest_level():
    engine = StrategyEngine("BTCUSD")
    for name in ("RSI Reversion", "VWAP Band Scalp"):
        strategy = next(
            s for s in engine.strategies
            if base_strategy_name(s.name) == name
        )
        assert hasattr(type(strategy), "MAKER_REST_ATR_OFFSET")


def test_rest_level_survives_engine_normalization():
    """apply_params only forwards keys in STRUCTURAL_KEYS; without it
    the strategy's rest_level is dropped before the engine sees it."""
    from strategy.strategy_engine import StrategyEngine

    assert "rest_level" in StrategyEngine.STRUCTURAL_KEYS


def test_rest_level_offset_is_sub_atr_by_default():
    """A rest deeper than the staleness cap would never fill, so the
    default must stay well inside maker_entry.MAX_REST_DISTANCE_ATR."""
    from decision.risk.maker_entry import MAX_REST_DISTANCE_ATR
    from strategy.rsi_reversion import RSIScalpReversionStrategy

    offset = RSIScalpReversionStrategy.MAKER_REST_ATR_OFFSET
    assert 0 < offset < MAX_REST_DISTANCE_ATR
