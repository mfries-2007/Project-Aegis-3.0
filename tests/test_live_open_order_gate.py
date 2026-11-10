"""Live opening orders stay blocked until pilot safeguards exist."""

from types import SimpleNamespace

import pytest

from execution.order_manager import OrderManager, OrderRejected


class _UnusedRiskGate:
    def check_order(self, request):
        raise AssertionError("live opening order reached risk sizing")


def _live_manager(monkeypatch):
    import config.exec_policy as policy
    import execution.config as execution_config

    monkeypatch.setattr(policy, "LIVE_ALLOWED", True)
    monkeypatch.setattr(execution_config, "LIVE_ALLOWED", True)
    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")
    monkeypatch.setenv("AEGIS_LIVE_CONFIRM", "I_UNDERSTAND")
    monkeypatch.setenv("DELTA_API_KEY", "test-key")
    monkeypatch.setenv("DELTA_API_SECRET", "test-secret")
    return OrderManager(
        safety=object(),
        env="live",
        client=object(),
        risk_gate=_UnusedRiskGate(),
    )


def test_live_market_open_is_blocked_before_risk_sizing(monkeypatch):
    manager = _live_manager(monkeypatch)

    with pytest.raises(OrderRejected, match="per-order operator confirmation"):
        manager.place_market_order(
            "XRPUSD", "BUY", 1, entry=0.50, stop_loss=0.49
        )


def test_live_limit_open_is_blocked_before_risk_sizing(monkeypatch):
    manager = _live_manager(monkeypatch)

    with pytest.raises(OrderRejected, match="per-order operator confirmation"):
        manager.place_limit_order(
            "XRPUSD", "BUY", 1, limit_price=0.50,
            entry=0.50, stop_loss=0.49,
        )


def test_demo_environment_remains_non_live(monkeypatch):
    from app.services import demo_trading_service as demo_module
    from app.services import execution_safety_service as safety_module

    monkeypatch.setenv("AEGIS_EXEC_ENV", "live")
    monkeypatch.setattr(
        safety_module.execution_safety_service, "_safety", object()
    )
    created = {}

    class FakeManager:
        def __init__(self, safety, env=None):
            created["env"] = env
            self.environment = SimpleNamespace(env=env)

        def attach_risk_gate(self, gate):
            self.risk_gate = gate

    class FakeGate:
        def attach_position_source(self, source):
            self.position_source = source

        def load_state_from_balance(self, source):
            self.balance_source = source

        def verify_exposure(self):
            return []

    from execution import order_manager, risk_gate

    monkeypatch.setattr(order_manager, "OrderManager", FakeManager)
    monkeypatch.setattr(risk_gate, "RiskGate", FakeGate)
    service = demo_module.DemoTradingService()
    service._wallet_balance_fn = lambda: lambda: 100.0
    service._open_positions_fn = lambda: lambda: []

    manager = service._get_manager()

    assert created["env"] == "testnet"
    assert manager.environment.env == "testnet"
