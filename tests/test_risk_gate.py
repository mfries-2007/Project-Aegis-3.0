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


def test_reduce_only_skips_sizing_but_keeps_limits():
    """A close cannot open risk: sizing must not run (the $15-balance
    deadlock found by the 2026-09-28 canary), but notional caps still
    apply to the lots being closed."""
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
    # Notional cap still enforced on the closing lots: 2000 lots
    # = 2000 * 0.001 BTC * 84k = $168k > the 100k cap.
    with pytest.raises(RiskGateBlocked):
        gate.check_order(
            OrderRiskRequest(
                symbol="BTCUSD",
                side="SELL",
                entry=84_000.0,
                stop_loss=83_400.0,
                lots=2000,
                reduce_only=True,
            )
        )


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
