"""The live micro-pilot's opening-size cap is enforced by the risk gate."""

import pytest

from config.exec_policy import LIVE_MAX_OPEN_LOTS
from execution.risk_gate import (
    AccountStateProvider,
    OrderRiskRequest,
    RiskGate,
    RiskGateBlocked,
)
from risk.risk_engine import RiskLimits


def _gate():
    balance = 10_000.0
    gate = RiskGate(
        limits=RiskLimits(max_notional=10_000_000),
        state=AccountStateProvider(
            balance=balance,
            peak_equity=balance,
            daily_start_equity=balance,
            current_equity=balance,
        ),
    )
    gate.attach_position_source(lambda: [])
    return gate


def _request(symbol, lots, *, reduce_only=False):
    price, stop = {
        "XRPUSD": (0.5000, 0.4900),
        "DOGEUSD": (0.100000, 0.099000),
    }[symbol]
    return OrderRiskRequest(
        symbol=symbol,
        side="BUY",
        entry=price,
        stop_loss=stop,
        lots=lots,
        reduce_only=reduce_only,
    )


@pytest.mark.parametrize("symbol", ["XRPUSD", "DOGEUSD"])
def test_live_opening_order_over_one_lot_is_refused(monkeypatch, symbol):
    import config.exec_policy as policy

    monkeypatch.setattr(policy, "LIVE_ALLOWED", True)
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")

    # Matched against the interpolated cap, not a literal: the ceiling
    # is an operator-set number (1 until 2026-10-29, 10 after) and a
    # literal "1 lot" stops matching the moment it moves.
    with pytest.raises(
        RiskGateBlocked,
        match=f"limited to {LIVE_MAX_OPEN_LOTS} lot",
    ):
        _gate().check_order(_request(symbol, LIVE_MAX_OPEN_LOTS + 1))


def test_live_one_lot_open_remains_eligible_for_other_risk_checks(monkeypatch):
    import config.exec_policy as policy

    monkeypatch.setattr(policy, "LIVE_ALLOWED", True)
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")

    result = _gate().check_order(_request("XRPUSD", LIVE_MAX_OPEN_LOTS))

    assert result["symbol"] == "XRPUSD"


def test_live_reduce_only_close_is_not_limited_by_opening_cap(monkeypatch):
    import config.exec_policy as policy

    monkeypatch.setattr(policy, "LIVE_ALLOWED", True)
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")

    result = _gate().check_order(
        _request("XRPUSD", LIVE_MAX_OPEN_LOTS + 1, reduce_only=True)
    )

    assert result["reduce_only"] is True
