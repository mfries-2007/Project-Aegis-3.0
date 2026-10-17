"""Tests for the execution risk gate (readiness Step 6 wiring)."""

import pytest

from execution.risk_gate import (
    AccountStateProvider,
    OrderRiskRequest,
    RiskGate,
    RiskGateBlocked,
    build_state_from_balance,
)


def gate_with(limits=None, **state_overrides):
    base = dict(
        balance=10_000,
        peak_equity=10_000,
        daily_start_equity=10_000,
        current_equity=10_000,
    )
    base.update(state_overrides)
    state = AccountStateProvider(**base)
    gate = RiskGate(limits=limits)
    gate.state = state
    # A source that REPORTS the positions under test, not an empty one.
    # These tests isolate sizing, drawdown, streak and correlation
    # arithmetic; a source returning [] would silently overwrite the
    # open_positions the correlation test sets, and the gate would then
    # never see the cluster it is meant to reject.
    positions = list(base.get("open_positions") or [])
    gate.attach_position_source(lambda: positions)
    return gate


REQUEST = dict(
    symbol="BTCUSD",
    side="BUY",
    entry=77_900.0,
    stop_loss=77_800.0,
)


from risk.risk_engine import RiskLimits


def test_check_order_returns_risk_based_sizing():
    # Pilot notional cap raised: this test isolates the sizing math.
    gate = gate_with(limits=RiskLimits(max_notional=1_000_000))
    sizing = gate.check_order(OrderRiskRequest(**REQUEST))
    # $100 risk / 100-point stop / 0.001 lot -> 1000 lots = 1.0 BTC max
    assert sizing["lots"] == 1000
    assert sizing["notional"] == pytest.approx(1000 * 0.001 * 77_900)


def test_check_order_refuses_without_state():
    gate = RiskGate()
    with pytest.raises(RiskGateBlocked, match="no account state"):
        gate.check_order(OrderRiskRequest(**REQUEST))


def test_check_order_refuses_bad_levels():
    gate = gate_with()
    with pytest.raises(RiskGateBlocked, match="invalid entry"):
        gate.check_order(
            OrderRiskRequest(symbol="BTCUSD", side="BUY", entry=0, stop_loss=100)
        )
    with pytest.raises(RiskGateBlocked, match="invalid entry/stop"):
        gate.check_order(
            OrderRiskRequest(symbol="BTCUSD", side="BUY", entry=100, stop_loss=100)
        )


def test_reduce_only_skips_sizing_never_the_halt_guards():
    """A close cannot open risk: sizing must not run (the $15-balance
    deadlock found by the 2026-09-28 canary). The halt guards DO still
    run -- this is the narrow half of the exemption."""
    gate = gate_with(limits=RiskLimits(max_notional=100_000))
    result = gate.check_order(
        OrderRiskRequest(
            symbol="BTCUSD",
            side="SELL",
            entry=84_000.0,
            stop_loss=83_400.0,
            lots=1,
            reduce_only=True,
        )
    )
    assert result["lots"] == 1
    assert result["risk_amount"] == 0.0
    assert result["reduce_only"] is True
    # A halted account refuses the close too. (This used to assert the
    # notional cap instead -- 2000 lots of closing notional over a 100k
    # cap was refused, which stranded any position larger than the cap.
    # Measured 2026-10-16: the demo account could not flatten three stale
    # legs for exactly that reason.)
    with pytest.raises(RiskGateBlocked, match="consecutive_losses"):
        gate_with(consecutive_losses=5).check_order(
            OrderRiskRequest(
                symbol="BTCUSD",
                side="SELL",
                entry=84_000.0,
                stop_loss=83_400.0,
                lots=1,
                reduce_only=True,
            )
        )


def test_reduce_only_close_over_the_cap_where_an_open_is_refused():
    """Positive control for the exemption: on ONE limit that binds, the
    opening order is refused and the close is not."""
    gate = gate_with(limits=RiskLimits(max_notional=50_000))
    # ~1000 lots at 77,900 = $77.9k of OPENING notional against a 50k cap.
    with pytest.raises(RiskGateBlocked, match="max_notional"):
        gate.check_order(OrderRiskRequest(**REQUEST))
    # 2000 lots at 84k = $168k of CLOSING notional. Allowed: closing it
    # is the fix, and a cap that refuses the fix is the defect.
    sizing = gate.check_order(
        OrderRiskRequest(
            symbol="BTCUSD",
            side="SELL",
            entry=84_000.0,
            stop_loss=83_400.0,
            lots=2000,
            reduce_only=True,
        )
    )
    assert sizing["lots"] == 2000
    assert sizing["reduce_only"] is True


def test_check_order_refuses_oversized_request():
    gate = gate_with(limits=RiskLimits(max_notional=1_000_000))
    with pytest.raises(RiskGateBlocked, match="exceeds risk-based"):
        gate.check_order(OrderRiskRequest(**REQUEST, lots=1001))


def test_check_order_allows_size_at_or_under_max():
    gate = gate_with(limits=RiskLimits(max_notional=1_000_000))
    sizing = gate.check_order(OrderRiskRequest(**REQUEST, lots=1000))
    assert sizing["lots"] == 1000


def test_default_pilot_notional_cap_binds():
    """With default micro-live limits, the $250 cap binds before sizing."""
    gate = gate_with()  # default RiskLimits: max_notional=250
    with pytest.raises(RiskGateBlocked, match="max_notional"):
        gate.check_order(OrderRiskRequest(**REQUEST))


def test_check_order_enforces_drawdown_gate():
    gate = gate_with(peak_equity=10_000, current_equity=9_400)  # 6% down
    with pytest.raises(RiskGateBlocked, match="daily_drawdown"):
        gate.check_order(OrderRiskRequest(**REQUEST))


def test_check_order_enforces_streak_gate():
    gate = gate_with(consecutive_losses=5)
    with pytest.raises(RiskGateBlocked, match="consecutive_losses"):
        gate.check_order(OrderRiskRequest(**REQUEST))


def test_check_order_enforces_correlation_gate():
    gate = gate_with(open_positions=[{"symbol": "ETHUSD", "notional": 50.0}])
    with pytest.raises(RiskGateBlocked, match="correlation_exposure"):
        gate.check_order(OrderRiskRequest(**REQUEST))


def test_balance_provider_fail_closed():
    def broken():
        raise RuntimeError("wallet unavailable")

    with pytest.raises(RiskGateBlocked, match="wallet unavailable"):
        build_state_from_balance(broken)
    with pytest.raises(RiskGateBlocked, match="positive"):
        build_state_from_balance(lambda: 0.0)


def test_provider_updaters_track_streak_and_peak():
    provider = AccountStateProvider(
        balance=1_000, peak_equity=1_000,
        daily_start_equity=1_000, current_equity=1_000,
    )
    provider.record_loss()
    provider.record_loss()
    assert provider.consecutive_losses == 2
    provider.record_win()
    assert provider.consecutive_losses == 0
    provider.record_equity(1_200)
    assert provider.peak_equity == 1_200
    provider.record_equity(1_100)
    assert provider.peak_equity == 1_200  # peak never decreases


def test_an_unreadable_source_refuses_an_opening_order():
    """A source that cannot read the venue is NOT a flat account.

    This is the state behind the 2026-10-16 finding: the reader called an
    endpoint the venue refuses, every refresh failed, and the aggregate
    caps passed against an empty list while the account held three legs.
    Opening an order has to be refused; a close must not be.
    """
    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(lambda: None)

    with pytest.raises(RiskGateBlocked, match="could not read the venue"):
        gate.check_order(OrderRiskRequest(**REQUEST))


def test_a_reduce_only_close_survives_an_unreadable_source():
    """A close shrinks exposure, so it must stay possible exactly when
    the gate is blind."""
    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(lambda: None)

    sized = gate.check_order(OrderRiskRequest(**REQUEST, reduce_only=True))
    assert sized["reduce_only"] is True


def test_verify_exposure_refuses_a_blind_gate():
    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(lambda: None)

    with pytest.raises(RiskGateBlocked, match="cannot verify exposure"):
        gate.verify_exposure()


def test_verify_exposure_returns_the_book_it_read():
    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(
        lambda: [{"symbol": "XRPUSD", "side": "BUY", "quantity": 1.0,
                  "notional": 1.4}]
    )

    assert len(gate.verify_exposure()) == 1
    # ... and the read reached the caps: the refusal is now the REAL
    # position cap (one open position against max_open_positions=1),
    # not "could not read the venue". That distinction is the whole fix.
    with pytest.raises(RiskGateBlocked, match="max_open_positions"):
        gate.check_order(OrderRiskRequest(**REQUEST))
