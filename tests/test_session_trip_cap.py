"""Session trip-cap policy: daily trip cap + session stop-out limit.

Pins decision/risk/session_trip_cap.py — the rail that counts LIVE TRADES
OPENED (not signals) per symbol per day and per session, and blocks further
opens when either the daily trip cap (3/symbol) or the session stop-out
limit (2, halts the session) is hit.

This is the rail that would have blocked the 4th XRP Order Block on
2026-10-06 (see reports/xrp_stopout_dissection.md).
"""

import pytest

from decision.risk.session_trip_cap import (
    MAX_SESSION_STOP_OUTS,
    MAX_TRIPS_PER_SYMBOL_PER_DAY,
    RAISE_ON_SESSION_HALT,
    SessionHalted,
    SessionTripCap,
)


# ------------------------------------------------------------------
# Module constants — the policy defaults.
# ------------------------------------------------------------------


def test_defaults_are_the_demo_policy():
    assert isinstance(MAX_TRIPS_PER_SYMBOL_PER_DAY, int) and MAX_TRIPS_PER_SYMBOL_PER_DAY == 3
    assert isinstance(MAX_SESSION_STOP_OUTS, int) and MAX_SESSION_STOP_OUTS == 2
    assert RAISE_ON_SESSION_HALT is False


# ------------------------------------------------------------------
# Construction: defaults, overrides.
# ------------------------------------------------------------------


def test_default_policy_starts_empty():
    p = SessionTripCap()
    snap = p.snapshot()
    assert snap["trips_per_symbol"] == {}
    assert snap["stop_out_count"] == 0
    assert snap["halted"] is False


def test_policy_accepts_overrides():
    p = SessionTripCap(
        max_trips_per_symbol_per_day=5,
        max_session_stop_outs=1,
        raise_on_session_halt=True,
    )
    assert p.max_trips_per_symbol_per_day == 5
    assert p.max_session_stop_outs == 1
    assert p.raise_on_session_halt is True


# ------------------------------------------------------------------
# Daily trip cap: 3 opens per symbol per day.
# ------------------------------------------------------------------


def test_may_open_allows_the_first_few_trips():
    p = SessionTripCap(max_trips_per_symbol_per_day=3)
    for _ in range(3):
        assert p.may_open("XRPUSD") is True
        p.record_open("XRPUSD")
    assert p.may_open("XRPUSD") is False


def test_trip_count_is_per_symbol():
    p = SessionTripCap(max_trips_per_symbol_per_day=2)
    p.record_open("XRPUSD")
    p.record_open("XRPUSD")
    assert p.may_open("XRPUSD") is False
    # A different symbol is unaffected.
    assert p.may_open("BTCUSD") is True
    p.record_open("BTCUSD")
    assert p.may_open("BTCUSD") is True


def test_trip_count_resets_on_a_new_day():
    p = SessionTripCap(max_trips_per_symbol_per_day=2)
    p.record_open("XRPUSD")
    p.record_open("XRPUSD")
    assert p.may_open("XRPUSD") is False
    # Simulate a "new day" by stamping the previous day with a sentinel
    # that can never equal the real UTC date. This must NOT be a literal
    # date: hardcoding "2026-10-07" made the test pass every day except
    # 2026-10-07, when the "previous" day became the current one and the
    # count never reset.
    p._trip_day["XRPUSD"] = "1970-01-01"
    assert p.may_open("XRPUSD") is False  # count still 2 until record_open resets it
    p.record_open("XRPUSD")  # new day -> reset to 1
    assert p.may_open("XRPUSD") is True


def test_record_open_increments():
    p = SessionTripCap(max_trips_per_symbol_per_day=5)
    assert p.snapshot()["trips_per_symbol"].get("XRPUSD", 0) == 0
    p.record_open("XRPUSD")
    p.record_open("XRPUSD")
    assert p.snapshot()["trips_per_symbol"]["XRPUSD"] == 2


# ------------------------------------------------------------------
# Session stop-out limit: 2 stop-outs halts the session.
# ------------------------------------------------------------------


def test_session_halts_after_max_stop_outs():
    p = SessionTripCap(max_session_stop_outs=2)
    assert p.may_open("XRPUSD") is True
    p.record_stop_out()
    assert p.may_open("XRPUSD") is True
    p.record_stop_out()
    assert p.is_halted() is True
    assert p.may_open("XRPUSD") is False
    assert p.may_open("BTCUSD") is False  # halt is across all symbols


def test_stop_out_count_is_session_wide():
    p = SessionTripCap(max_session_stop_outs=2)
    p.record_stop_out()
    p.record_stop_out()
    assert p.snapshot()["stop_out_count"] == 2


def test_reset_stop_out_clears_the_halt():
    p = SessionTripCap(max_session_stop_outs=1)
    p.record_stop_out()
    assert p.is_halted() is True
    p.reset_stop_out_count()
    assert p.is_halted() is False
    assert p.may_open("XRPUSD") is True


# ------------------------------------------------------------------
# Hard-halt path: RAISE_ON_SESSION_HALT raises on open when halted.
# ------------------------------------------------------------------


def test_raises_when_halted_and_raise_on_session_halt():
    p = SessionTripCap(max_session_stop_outs=1, raise_on_session_halt=True)
    p.record_stop_out()
    assert p.is_halted() is True
    with pytest.raises(SessionHalted):
        p.record_open("XRPUSD")


def test_does_not_raise_when_not_halted():
    p = SessionTripCap(max_session_stop_outs=2, raise_on_session_halt=True)
    p.record_open("XRPUSD")  # not halted — no raise


# ------------------------------------------------------------------
# Snapshot introspection.
# ------------------------------------------------------------------


def test_snapshot_reports_halted_state():
    p = SessionTripCap(max_session_stop_outs=2)
    p.record_stop_out()
    p.record_stop_out()
    snap = p.snapshot()
    assert snap["halted"] is True
    assert snap["stop_out_count"] == 2
    assert snap["max_session_stop_outs"] == 2


def test_snapshot_reports_trip_counts():
    p = SessionTripCap(max_trips_per_symbol_per_day=3)
    p.record_open("XRPUSD")
    p.record_open("XRPUSD")
    snap = p.snapshot()
    assert snap["trips_per_symbol"]["XRPUSD"] == 2
    assert snap["max_trips_per_symbol_per_day"] == 3
