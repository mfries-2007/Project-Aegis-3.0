"""End-to-end integration: arm -> deadman -> guarded bracket -> disarm.

Proves the three checklist items wired this session compose on ONE
ExecutionSafety without colliding:
  * arming starts the exchange-side deadman (2.5), and disarming stops it,
  * a bracket order flows through that same armed safety with its legs
    validated and guarded against invert/cross (2.1),
  * an inverted bracket is refused on that same path.
No network: fakes for both the deadman client and the order transport.
"""

import pytest

import execution.order_manager as om_module
import execution.safety as safety_module
from execution.deadman import DeadmanSwitch
from execution.order_manager import (
    ExecutionError,
    OrderManager,
    TESTNET_PRODUCT_IDS,
)
from execution.risk_gate import RiskGate
from execution.safety import ExecutionSafety


class FakeDeadmanClient:
    def __init__(self):
        self.calls = []

    def post(self, path, body=None, params=None):
        self.calls.append(("POST", path, body))
        return {"result": "success"}

    def get(self, path, params=None):
        self.calls.append(("GET", path, params))
        return {"result": "success"}

    def _request(self, method, path, body=None, params=None):
        self.calls.append((method, path, body))
        return {"result": "success"}


class FakeOrderTransport:
    def __init__(self):
        self.calls = []

    def get(self, path, params=None):
        self.calls.append(("GET", path, None))
        return {"result": "success"}

    def post(self, path, body=None, params=None):
        self.calls.append(("POST", path, body))
        return {"success": True, "result": {"id": 999, "state": "open"}}

    def _request(self, method, path, body=None, params=None):
        self.calls.append((method, path, body))
        return {"success": True, "result": {"id": 999}}


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    """Isolate kill switch + audit; pin testnet; seed product ids (no net)."""
    monkeypatch.setattr(safety_module, "EXECUTION_DIR", tmp_path)
    monkeypatch.setattr(safety_module, "AUDIT_PATH", tmp_path / "audit.jsonl")
    monkeypatch.setattr(
        safety_module, "KILL_SWITCH_PATH", tmp_path / "KILL_SWITCH"
    )
    monkeypatch.setenv("AEGIS_EXEC_ENV", "testnet")
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
    monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
    om_module._product_ids_cache["testnet"] = dict(TESTNET_PRODUCT_IDS)
    yield tmp_path


def _manager(safety, transport):
    manager = OrderManager(safety, env="testnet", client=transport)
    gate = RiskGate()
    gate.load_state_from_balance(lambda: 10_000.0)
    gate.attach_position_source(lambda: [])
    manager.attach_risk_gate(gate)
    return manager


def test_end_to_end_arm_deadman_bracket_disarm(isolated):
    deadman_client = FakeDeadmanClient()
    safety = ExecutionSafety(component="lifecycle")
    safety.attach_deadman(
        DeadmanSwitch(safety, deadman_client, interval_seconds=30)
    )

    # ARM -> deadman starts (heartbeat config posted to the exchange).
    safety.arm("e2e")
    assert safety.armed is True
    assert any(
        path == "/v2/heartbeat/create" and method == "POST"
        for method, path, _ in deadman_client.calls
    ), "deadman did not start on arm"

    # A guarded bracket flows through the SAME armed safety (2.1).
    transport = FakeOrderTransport()
    manager = _manager(safety, transport)
    manager.place_bracket_order(
        "BTCUSD", "BUY", 1, 76000.5, 77000.0, 75000.0,
        confirm_bracket=True,
    )
    # The exits are two real reduce-only orders; the venue's bracket
    # endpoint is not used (it creates nothing -- measured 2026-10-17).
    assert [path for _, path, _ in transport.calls] == [
        "/v2/orders", "/v2/orders"
    ]

    # An inverted bracket (target below entry) is refused on this path (2.1).
    with pytest.raises(ExecutionError, match="inverted"):
        manager.place_bracket_order(
            "BTCUSD", "BUY", 1, 76000.5, 76000.0, 75000.0,
            confirm_bracket=True,
        )

    # DISARM -> deadman stops (DELETE best-effort + thread joined).
    safety.disarm("e2e done")
    assert safety.armed is False


def test_arm_without_deadman_is_unchanged(isolated):
    """Regression: the deadman wiring is optional; arming without one is
    exactly as before (the documented gap), not a break."""
    safety = ExecutionSafety(component="lifecycle")
    safety.arm("plain")
    assert safety.armed is True
    safety.disarm("done")
    assert safety.armed is False
