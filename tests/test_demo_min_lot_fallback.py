"""Demo-rehearsal min-lot fallback in the risk gate (2026-10-02).

The testnet wallet (~$10) cannot fund one BTC/ETH lot at 1% risk, so
the demo autopilot was refused 93 times in a row (sizing floors to 0
lots). The gate gains an OPT-IN min_risk_fraction attribute: when set
(demo service only), a 0-lot sizing falls back to 1 lot provided the
one-lot risk stays within the fraction of balance AND is survivable.
Live never sets it — sizing stays pure risk-based, fail-closed.
"""
import pytest

from execution.risk_gate import AccountStateProvider, OrderRiskRequest, RiskGate, RiskGateBlocked
from risk.risk_engine import RiskLimits


BTC_ENTRY = 100_000.0
BTC_STOP = 99_500.0  # 500-point stop
BTC_LOT = 0.001  # 1 lot risk = $0.50


def _state(balance):
    state = AccountStateProvider(
        balance=balance,
        peak_equity=balance,
        daily_start_equity=balance,
        current_equity=balance,
    )
    return state


def _gate_with_empty_source(balance):
    """A gate with an EMPTY position source, not a missing one.

    These tests isolate the min-lot sizing fallback, not exposure. The
    gate now refuses to size an opening order it cannot verify exposure
    for, and an empty source says "I checked, nothing is open" -- which
    is the accurate account state for a sizing unit test. A missing
    source would mean the opposite: that nothing is known.
    """
    gate = RiskGate(state=_state(balance))
    gate.attach_position_source(lambda: [])
    return gate


def _request(lots=1):
    return OrderRiskRequest(
        symbol="BTCUSD",
        side="BUY",
        entry=BTC_ENTRY,
        stop_loss=BTC_STOP,
        lots=lots,
        risk_per_trade_pct=0.01,
    )


def test_live_gate_keeps_pure_risk_sizing():
    """Without min_risk_fraction (live), a $10 wallet cannot trade:
    1% risk = $0.10 < $0.50 per-lot risk -> floors to 0 lots -> refuse."""
    gate = _gate_with_empty_source(10.0)
    with pytest.raises(RiskGateBlocked):
        gate.check_order(_request())


def test_demo_fallback_trades_one_survivable_lot():
    """With min_risk_fraction set (demo), the same $10 wallet trades
    exactly 1 lot: $0.50 risk = 5% of balance, inside the 10% cap."""
    gate = _gate_with_empty_source(10.0)
    gate.min_risk_fraction = 0.10
    size = gate.check_order(_request())
    assert size["lots"] == 1
    assert size["demo_min_lot_fallback"] is True
    assert size["risk_amount"] == pytest.approx(0.50)
    assert size["notional"] == pytest.approx(100.0)


def test_demo_fallback_refuses_unsurvivable_lot():
    """Fallback is still fail-closed: a lot risking more than the
    fraction of balance (or the whole balance) must refuse."""
    gate = _gate_with_empty_source(4.0)  # $0.50 risk = 12.5% > 10%
    gate.min_risk_fraction = 0.10
    with pytest.raises(RiskGateBlocked):
        gate.check_order(_request())

    gate2 = _gate_with_empty_source(0.30)  # lot risk exceeds balance itself
    gate2.min_risk_fraction = 0.10
    with pytest.raises(RiskGateBlocked):
        gate2.check_order(_request())


def test_demo_fallback_never_exceeds_risk_max_when_rich():
    """A wallet that risk-sizes to >= 1 lot bypasses the fallback
    entirely (normal path), and the requested-lots cap still applies."""
    gate = _gate_with_empty_source(100_000.0)
    gate.min_risk_fraction = 0.10
    size = gate.check_order(_request(lots=1))
    assert size["lots"] >= 1
    assert "demo_min_lot_fallback" not in size
    # Requesting far above the risk max is refused as before.
    with pytest.raises(RiskGateBlocked):
        gate.check_order(_request(lots=1000))
