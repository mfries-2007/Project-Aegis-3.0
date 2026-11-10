"""The narrow door to a real order, and the wall that stays standing.

These tests pin the operator-approved live-opening scope and per-order
confirmation. Research availability is independent of real-order permission.
"""

from __future__ import annotations

import pytest

from execution.live_scope import (
    LiveOpeningAuthorization,
    LiveScopeRefused,
    scope_permits,
    ticket_phrase,
)


# --------------------------------------------------------------- scope


def test_xrp_is_open_in_its_frozen_swing_cell_only():
    """Sign-off 5d (2026-10-27): XRP's frozen SWING cell is in.

    Its SCALP cell was never frozen, so SCALP stays refused -- the
    widening is cell-exact, not a symbol-wide one.
    """
    ok, why = scope_permits("XRPUSD", "SWING", "XRP Order Block")
    assert ok, why

    ok, why = scope_permits("XRPUSD", "SCALP", "XRP Order Block")
    assert not ok
    assert "scope" in why

    # A different strategy on the same symbol and mode is still out.
    ok, _ = scope_permits("XRPUSD", "SWING", "XRP Momentum")
    assert not ok


def test_the_three_frozen_swing_cells_are_each_permitted():
    """The exact cells the operator opened at the Go/No-Go."""
    cells = (
        ("DOGEUSD", "Order Block"),
        ("ETHUSD", "ETH ADX Pullback"),
        ("XRPUSD", "XRP Order Block"),
    )
    for symbol, strategy in cells:
        ok, why = scope_permits(symbol, "SWING", strategy)
        assert ok, (symbol, strategy, why)


def test_a_frozen_cell_cannot_be_reached_through_a_different_mode():
    """ETH's frozen cell is ADX Pullback, not the §J Order Block pair."""
    # Admitted only in SWING, with the cell's own strategy marker...
    assert scope_permits("ETHUSD", "SWING", "ETH ADX Pullback")[0]
    # ...and that marker grants nothing on another symbol or in SCALP.
    assert not scope_permits("XRPUSD", "SWING", "XRP ADX Pullback")[0]
    assert not scope_permits("ETHUSD", "SCALP", "ETH ADX Pullback")[0]


def test_remaining_pilot_symbols_are_permitted_in_both_modes():
    """DOGE and ETH retain their operator-approved §J live scope."""
    for symbol in ("DOGEUSD", "ETHUSD"):
        for mode in ("SCALP", "SWING"):
            ok, why = scope_permits(symbol, mode, "Order Block")
            assert ok, (symbol, mode, why)


def test_the_rest_are_still_outside_the_scope():
    for symbol in ("BTCUSD", "SOLUSD", "PAXGUSD"):
        ok, why = scope_permits(symbol, "SWING", "Order Block")
        assert not ok, symbol
        assert "scope" in why


def test_a_refusal_names_the_scope_it_missed():
    ok, why = scope_permits("SOLUSD", "SWING", "SOL Order Block")
    assert not ok
    assert "scope" in why
    assert "DOGEUSD" in why  # the refusal lists what IS permitted


def test_momentum_remains_outside_live_strategy_scope():
    for mode in ("SCALP", "SWING"):
        ok, _ = scope_permits("DOGEUSD", mode, "DOGE Momentum")
        assert not ok


def test_a_missing_strategy_is_refused():
    ok, _ = scope_permits("DOGEUSD", "SWING", None)
    assert not ok


# ------------------------------------------------------------- ticket


def test_phrase_names_every_number_the_operator_is_approving():
    phrase = ticket_phrase("XRPUSD", "BUY", 1, 1.3006, 1.2967, 1.3119)
    assert phrase == "CONFIRM XRPUSD BUY 1L @1.3006 SL1.2967 TP1.3119"


def test_exact_phrase_builds_an_authorisation():
    phrase = ticket_phrase("DOGEUSD", "BUY", 1, 1.3006, 1.2967, 1.3119)
    authorization = LiveOpeningAuthorization.from_ticket(
        symbol="DOGEUSD",
        side="BUY",
        lots=1,
        entry=1.3006,
        stop_loss=1.2967,
        take_profit=1.3119,
        trade_mode="SWING",
        strategy="DOGE Order Block",
        confirmation=phrase,
    )
    authorization.enforce(
        symbol="DOGEUSD", side="BUY", lots=1,
        entry=1.3006, stop_loss=1.2967,
    )


def test_a_phrase_for_a_different_order_is_refused():
    wrong = ticket_phrase("DOGEUSD", "BUY", 2, 1.3006, 1.2967, 1.3119)
    with pytest.raises(LiveScopeRefused, match="typed exactly"):
        LiveOpeningAuthorization.from_ticket(
            symbol="DOGEUSD",
            side="BUY",
            lots=1,
            entry=1.3006,
            stop_loss=1.2967,
            take_profit=1.3119,
            trade_mode="SWING",
            strategy="DOGE Order Block",
            confirmation=wrong,
        )


def test_an_authorisation_cannot_be_replayed_with_a_different_stop():
    phrase = ticket_phrase("DOGEUSD", "BUY", 1, 1.3006, 1.2967, 1.3119)
    authorization = LiveOpeningAuthorization.from_ticket(
        symbol="DOGEUSD",
        side="BUY",
        lots=1,
        entry=1.3006,
        stop_loss=1.2967,
        take_profit=1.3119,
        trade_mode="SWING",
        strategy="DOGE Order Block",
        confirmation=phrase,
    )
    # Same phrase, but the order that would be sent has no stop at all
    # inside the ticket's geometry.
    with pytest.raises(LiveScopeRefused):
        authorization.enforce(
            symbol="DOGEUSD", side="BUY", lots=1,
            entry=1.3006, stop_loss=1.2000,
        )
    with pytest.raises(LiveScopeRefused):
        authorization.enforce(
            symbol="BTCUSD", side="BUY", lots=1,
            entry=1.3006, stop_loss=1.2967,
        )


# ------------------------------------------------------------ freshness


def test_check_stale_reads_the_newest_bar_not_the_last_row():
    import time

    from tools.live_trade import check_stale

    now = time.time()
    candles = [
        {"time": int(now - 120)},
        {"time": int(now)},
        {"time": int(now - 60)},
    ]
    age = check_stale(candles)
    assert 0 <= age < 5


def test_an_empty_or_timeless_series_reads_as_infinite_age():
    """A long-dead archive must never look like a fresh market."""
    from tools.live_trade import check_stale

    assert check_stale([]) == float("inf")
    assert check_stale([{"time": 0}]) == float("inf")


# ------------------------------------------------------- order manager


def _live_manager(monkeypatch, transport):
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")
    monkeypatch.setenv("AEGIS_LIVE_CONFIRM", "I_UNDERSTAND")
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    monkeypatch.setenv("DELTA_API_KEY", "k")
    monkeypatch.setenv("DELTA_API_SECRET", "s")

    from execution.order_manager import OrderManager
    from execution.safety import ExecutionSafety
    import execution.order_manager as module

    module._product_ids_cache["live"] = dict(module.TESTNET_PRODUCT_IDS)
    # The audit journal is not under test; a refusal must not append to
    # the operator's real audit file from a unit test.
    monkeypatch.setattr(module, "append_event", lambda *a, **k: None)

    safety = ExecutionSafety(component="tests")
    safety.arm("test")
    return OrderManager(safety, env="live", client=transport)


class _Transport:
    def __init__(self):
        self.sent = []

    def post(self, path, body=None):
        self.sent.append((path, body))
        return {"result": {"id": 1, "state": "open"}}

    def get(self, path, params=None):
        return {"result": []}


def test_live_opening_without_an_authorisation_is_still_refused(
    monkeypatch, tmp_path
):
    transport = _Transport()
    manager = _live_manager(monkeypatch, transport)
    from execution.order_manager import OrderRejected

    with pytest.raises(OrderRejected, match="per-order"):
        manager.place_market_order(
            "DOGEUSD", "BUY", 1, entry=1.30, stop_loss=1.29,
        )
    assert transport.sent == []


def test_live_opening_for_an_unauthorised_symbol_is_refused(
    monkeypatch, tmp_path
):
    transport = _Transport()
    manager = _live_manager(monkeypatch, transport)

    phrase = ticket_phrase("BTCUSD", "BUY", 1, 76000.0, 75000.0, 79000.0)
    with pytest.raises(LiveScopeRefused, match="scope"):
        LiveOpeningAuthorization.from_ticket(
            symbol="BTCUSD", side="BUY", lots=1, entry=76000.0,
            stop_loss=75000.0, take_profit=79000.0, trade_mode="SWING",
            strategy="Order Block", confirmation=phrase,
        )
    assert transport.sent == []
