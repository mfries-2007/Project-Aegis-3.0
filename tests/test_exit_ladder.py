"""Staged exit ladder (2026-10-02).

The demo autopilot's exit was a single take-profit plus a single stop.
This pins the ladder that scales out at tiers and ratchets the stop,
including the two bugs the first implementation had:

- the ratchet jumped straight to TP1 instead of break-even, which a
  stop already sitting at TP1 would have been taken out by the same
  move that filled it;
- `tiers_filled` compared the wrong quantities and reported the tiers
  backwards.
"""

import pytest

from config.instruments import lot_size
from execution.exit_ladder import build_ladder, next_stop, tiers_filled

BTC_LOT = lot_size("BTCUSD")
ENTRY, STOP = 100.0, 99.0


def _ladder(quantity=0.010):
    return build_ladder("BUY", ENTRY, STOP, quantity, lot_size=BTC_LOT)


# ---------------------------------------------------------------
# Ladder construction
# ---------------------------------------------------------------


def test_ladder_splits_into_three_tiers_at_one_two_three_r():
    plan = _ladder()
    assert [leg["r"] for leg in plan["legs"]] == [1.0, 2.0, 3.0]
    assert [leg["price"] for leg in plan["legs"]] == [101.0, 102.0, 103.0]


def test_ladder_sizes_follow_thirty_thirty_forty():
    plan = _ladder()
    assert [leg["lots"] for leg in plan["legs"]] == [0.003, 0.003, 0.004]


def test_ladder_always_covers_the_whole_position():
    """Rounding can leave size unassigned. It must go to the last leg —
    an unmanaged residual position is worse than an odd split."""
    for lots in range(1, 40):
        plan = build_ladder(
            "BUY", ENTRY, STOP, lots * BTC_LOT, lot_size=BTC_LOT
        )
        if not plan["legs"]:
            continue
        assert sum(leg["lots"] for leg in plan["legs"]) == pytest.approx(
            lots * BTC_LOT
        ), f"{lots} lots left size unassigned"


def test_ladder_never_emits_fractional_lots():
    """The exchange rejects fractional lots, and a rejected order at
    send time looks like 'the autopilot sometimes does nothing'."""
    plan = _ladder()
    for leg in plan["legs"]:
        assert (leg["lots"] / BTC_LOT) == int(leg["lots"] / BTC_LOT)


def test_a_single_lot_cannot_be_split_and_says_so():
    plan = build_ladder("BUY", ENTRY, STOP, BTC_LOT, lot_size=BTC_LOT)
    assert plan["legs"] == []
    assert "small" in plan["reason"]


def test_sell_ladder_mirrors_below_entry():
    plan = build_ladder("SELL", 100.0, 101.0, 0.010, lot_size=BTC_LOT)
    assert [leg["price"] for leg in plan["legs"]] == [99.0, 98.0, 97.0]


def test_bad_inputs_are_refused_not_crashed():
    for args in (
        ("WAIT", 100.0, 99.0, 0.01),
        ("BUY", None, 99.0, 0.01),
        ("BUY", 100.0, 100.0, 0.01),   # degenerate geometry
        ("BUY", 100.0, 99.0, 0.0),
    ):
        plan = build_ladder(args[0], args[1], args[2], args[3],
                            lot_size=BTC_LOT)
        assert plan["legs"] == []


# ---------------------------------------------------------------
# The ratchet — one tier BEHIND the fills
# ---------------------------------------------------------------


def test_stop_ratchets_to_break_even_after_the_first_tier():
    plan = _ladder()
    stop = next_stop(STOP, "BUY", ENTRY, [1.0], plan["legs"])
    assert stop == pytest.approx(ENTRY), (
        "after TP1 fills the stop must be break-even, not TP1 — a stop "
        "at TP1 is taken out by the same move that filled it"
    )


def test_stop_locks_tier_one_after_the_second_tier():
    plan = _ladder()
    stop = STOP
    stop = next_stop(stop, "BUY", ENTRY, [1.0], plan["legs"])
    stop = next_stop(stop, "BUY", ENTRY, [1.0, 2.0], plan["legs"])
    assert stop == pytest.approx(101.0)


def test_stop_locks_tier_two_after_the_third_tier():
    plan = _ladder()
    stop = next_stop(STOP, "BUY", ENTRY, [1.0, 2.0, 3.0], plan["legs"])
    assert stop == pytest.approx(102.0)


def test_stop_never_loosens():
    """A ratcheting stop that can walk backwards is not a trailing
    stop."""
    plan = _ladder()
    ahead = next_stop(102.0, "BUY", ENTRY, [1.0], plan["legs"])
    assert ahead == 102.0


def test_sell_ratchet_mirrors():
    plan = build_ladder("SELL", 100.0, 101.0, 0.010, lot_size=BTC_LOT)
    assert next_stop(101.0, "SELL", 100.0, [1.0], plan["legs"]) == \
        pytest.approx(100.0)
    assert next_stop(101.0, "SELL", 100.0, [1.0, 2.0], plan["legs"]) == \
        pytest.approx(99.0)


def test_no_tiers_filled_leaves_the_stop_alone():
    plan = _ladder()
    assert next_stop(STOP, "BUY", ENTRY, [], plan["legs"]) == STOP


# ---------------------------------------------------------------
# Detecting which tiers filled
# ---------------------------------------------------------------


def test_tiers_filled_reports_in_order_as_size_leaves():
    plan = _ladder()
    entry_qty = 0.010
    assert tiers_filled(entry_qty, 0.010, plan["legs"]) == []
    assert tiers_filled(entry_qty, 0.007, plan["legs"]) == [1.0]
    assert tiers_filled(entry_qty, 0.004, plan["legs"]) == [1.0, 2.0]
    assert tiers_filled(entry_qty, 0.001, plan["legs"]) == [1.0, 2.0, 3.0]


def test_tiers_filled_is_invariant_to_position_size():
    """Guards the original bug: it compared consumed-against-remaining
    instead of released-against-leg, which reported the tiers
    backwards (a 1-lot release read as 'tier 3 filled')."""
    plan = _ladder()
    for size in (0.010, 0.005, 0.001):
        filled = tiers_filled(0.010, size, plan["legs"])
        assert filled == sorted(filled), f"tiers out of order at {size}"
        assert filled == [
            leg["r"] for leg in plan["legs"][: len(filled)]
        ], f"wrong tier set at {size}"


def test_tolerates_float_arithmetic_on_whole_lots():
    plan = _ladder()
    # 0.007000000000000001 — a float crumb must not leave tier 1
    # permanently 'unfilled'.
    assert tiers_filled(0.010, 0.007000000000000001, plan["legs"]) == [1.0]


def test_a_grown_position_fills_nothing():
    plan = _ladder()
    assert tiers_filled(0.010, 0.012, plan["legs"]) == []


# ---------------------------------------------------------------
# Demo service wiring
# ---------------------------------------------------------------


def test_ladder_is_off_by_default():
    """It changes how every demo position exits and the backtest has
    not measured it yet."""
    from app.services.demo_trading_service import demo_trading_service

    assert demo_trading_service.ladder_enabled() is False


def test_ladder_env_switch_turns_it_on(monkeypatch):
    from app.services.demo_trading_service import demo_trading_service

    monkeypatch.setenv("AEGIS_EXIT_LADDER", "1")
    assert demo_trading_service.ladder_enabled() is True
    monkeypatch.setenv("AEGIS_EXIT_LADDER", "0")
    assert demo_trading_service.ladder_enabled() is False


def test_ratchet_never_places_a_market_order():
    """Regression guard for a real safety bug: the first implementation
    ratcheted with a reduce_only MARKET order, which closes the entire
    position — the opposite of protecting it."""
    import inspect

    from app.services.demo_trading_service import demo_trading_service

    source = inspect.getsource(demo_trading_service._reconcile_ladder)
    assert "place_market_order" not in source
    assert "cancel_order" in source
    assert "place_bracket_order" in source