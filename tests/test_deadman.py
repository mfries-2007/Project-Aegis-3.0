"""Tests for the heartbeat deadman prototype (rollout plan Step C)."""

import os
import time

import pytest

import execution.safety as safety_module
from execution.deadman import DeadmanError, DeadmanSwitch
from execution.safety import ExecutionBlocked, ExecutionSafety


class FakeClient:
    """Session-like fake; records (method, path, body) tuples."""

    def __init__(self, fail_acks=False):
        self.calls = []
        self.fail_acks = fail_acks

    def post(self, path, body=None, params=None):
        self.calls.append(("POST", path, body))
        # An ack is the heartbeat POST carrying a positive ttl; the
        # disable call is the same path with ttl=0 and must not be made
        # to look like a failed ack.
        if self.fail_acks and path == "/v2/heartbeat" and (body or {}).get("ttl"):
            raise RuntimeError("network blip")
        return {"result": "success", "path": path}

    def get(self, path, params=None):
        self.calls.append(("GET", path, params))
        return {"result": "success", "path": path, "heartbeats": []}

    def _request(self, method, path, body=None, params=None):
        self.calls.append((method, path, body))
        return {"result": "success"}


@pytest.fixture()
def clean_kill_switch(tmp_path, monkeypatch):
    """Redirect the kill-switch file into tmp so tests never touch real data."""
    fake = tmp_path / "KILL_SWITCH"
    monkeypatch.setattr(safety_module, "KILL_SWITCH_PATH", fake)
    return fake


@pytest.fixture()
def armed_safety(clean_kill_switch):
    """Safety gate with AEGIS_EXEC_ARMED=1 set for the duration of a test."""
    os.environ["AEGIS_EXEC_ARMED"] = "1"
    try:
        safety = ExecutionSafety()
        safety.arm("test")
        yield safety
    finally:
        os.environ.pop("AEGIS_EXEC_ARMED", None)


def test_create_refuses_when_not_armed(clean_kill_switch):
    # No AEGIS_EXEC_ARMED env var: the safety gate must block everything.
    switch = DeadmanSwitch(ExecutionSafety(), FakeClient())
    with pytest.raises(ExecutionBlocked):
        switch.create()


def test_create_refused_under_kill_switch(clean_kill_switch):
    clean_kill_switch.write_text("")
    os.environ["AEGIS_EXEC_ARMED"] = "1"
    try:
        safety = ExecutionSafety()
        safety.arm("test")
        switch = DeadmanSwitch(safety, FakeClient())
        with pytest.raises(ExecutionBlocked, match="Kill switch"):
            switch.create()
    finally:
        os.environ.pop("AEGIS_EXEC_ARMED", None)


def test_create_and_acknowledge_happy_path(clean_kill_switch, armed_safety):
    client = FakeClient()
    switch = DeadmanSwitch(armed_safety, client, interval_seconds=30)

    assert switch.state == "idle"
    switch.create()
    assert switch.state == "created"
    # The body is the schema the venue accepted on 2026-10-17, not the
    # guessed one: create is a separate path, impact is "products", the
    # product list is required, and heartbeat_id is a STRING.
    assert ("POST", "/v2/heartbeat/create", {
        "config": [{"action": "cancel_orders", "unhealthy_count": 3}],
        "default_ttl": 30,
        "heartbeat_id": switch.heartbeat_id,
        "impact": "products",
        "product_symbols": ["BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD",
                            "XRPUSD", "PAXGUSD"],
    }) in client.calls
    assert isinstance(switch.heartbeat_id, str)

    switch.acknowledge()
    assert switch.state == "protected"
    assert switch.last_ack_at is not None
    assert ("POST", "/v2/heartbeat",
            {"ttl": 30, "heartbeat_id": switch.heartbeat_id}) in client.calls

    status = switch.status()
    assert status["heartbeats"] == []
    assert ("GET", "/v2/heartbeat", None) in client.calls


def test_start_refused_under_kill_switch(clean_kill_switch):
    clean_kill_switch.write_text("")
    os.environ["AEGIS_EXEC_ARMED"] = "1"
    try:
        safety = ExecutionSafety()
        safety.arm("test")
        switch = DeadmanSwitch(safety, FakeClient())
        with pytest.raises(DeadmanError, match="kill switch"):
            switch.start()
    finally:
        os.environ.pop("AEGIS_EXEC_ARMED", None)


def test_background_loop_acks_and_clean_stop(clean_kill_switch, armed_safety):
    client = FakeClient()
    switch = DeadmanSwitch(armed_safety, client, interval_seconds=2)
    switch.start()
    assert switch.state == "created"
    time.sleep(2.5)  # ack period = interval/2 = 1s
    acks = [c for c in client.calls
            if c[1] == "/v2/heartbeat" and (c[2] or {}).get("ttl")]
    assert len(acks) >= 1
    switch.stop(notify_exchange=True)
    assert switch.state == "stopped"
    # There is no DELETE route at this venue (measured 2026-10-17: both
    # /v2/heartbeat and /v2/heartbeat/<id> answer 404), so stopping means
    # acking with ttl=0.
    disabled = [c for c in client.calls
                if c[1] == "/v2/heartbeat" and (c[2] or {}).get("ttl") == 0]
    assert disabled, "stop() must disable the heartbeat, not just stop acking"


def test_transient_ack_failure_degrades_but_keeps_trying(
    clean_kill_switch, armed_safety
):
    client = FakeClient(fail_acks=True)
    switch = DeadmanSwitch(armed_safety, client, interval_seconds=2)
    switch.start()
    time.sleep(2.5)
    assert switch.state.startswith("degraded")  # blips observed live
    switch.stop(notify_exchange=False)
    assert switch.state == "stopped"
    # create still succeeded; the loop kept running through the blips
    assert any(c[1] == "/v2/heartbeat/create" for c in client.calls)


def test_stop_best_effort_delete_swallows_client_errors(
    clean_kill_switch, armed_safety
):
    class BrokenClient(FakeClient):
        def _request(self, method, path, body=None, params=None):
            raise RuntimeError("socket closed")

    switch = DeadmanSwitch(armed_safety, BrokenClient(), interval_seconds=30)
    switch.create()
    switch.stop(notify_exchange=True)  # must not raise
    assert switch.state == "stopped"


def test_double_start_refused(clean_kill_switch, armed_safety):
    switch = DeadmanSwitch(armed_safety, FakeClient(), interval_seconds=30)
    switch.start()
    try:
        with pytest.raises(DeadmanError, match="already started"):
            switch.start()
    finally:
        switch.stop(notify_exchange=False)
class TestDeadmanWiredIntoArmDisarm:
    """Checklist 2.5: the deadman is no longer only a manual-rehearsal
    prototype -- arm() starts an attached one, disarm() stops it."""

    def test_arm_starts_an_attached_deadman(self, armed_safety):
        client = FakeClient()
        deadman = DeadmanSwitch(armed_safety, client, interval_seconds=30)
        armed_safety.attach_deadman(deadman)
        # arm() already ran in the fixture BEFORE the deadman was attached,
        # so attach+start explicitly here mirrors the real order: the caller
        # attaches, then arms. Re-disarm first to get a clean slate.
        armed_safety.disarm("rewire")
        armed_safety.attach_deadman(deadman)
        armed_safety.arm("with deadman")
        try:
            assert deadman.state in ("created", "protected")
            # The heartbeat config was posted to the exchange.
            assert any(
                path == "/v2/heartbeat/create" and method == "POST"
                for method, path, _ in client.calls
            )
        finally:
            armed_safety.disarm("cleanup")
        assert deadman.state == "stopped"

    def test_disarm_stops_the_deadman(self, armed_safety):
        client = FakeClient()
        deadman = DeadmanSwitch(armed_safety, client)
        armed_safety.disarm("reset")
        armed_safety.attach_deadman(deadman)
        armed_safety.arm("start")
        assert deadman.state in ("created", "protected")
        armed_safety.disarm("stop it")
        assert deadman.state == "stopped"

    def test_arm_fails_closed_if_deadman_cannot_start(self, armed_safety):
        class ExplodingClient(FakeClient):
            def post(self, path, body=None, params=None):
                raise RuntimeError("exchange unreachable")

        deadman = DeadmanSwitch(armed_safety, ExplodingClient())
        armed_safety.disarm("reset")
        armed_safety.attach_deadman(deadman)
        with pytest.raises(ExecutionBlocked, match="deadman could not start"):
            armed_safety.arm("should fail closed")
        # And it must NOT be armed after the failed start.
        assert armed_safety.armed is False

    def test_arm_without_a_deadman_is_unchanged(self, armed_safety):
        """Regression: the wiring is optional. No deadman attached -> arm()
        behaves exactly as before (the documented gap, not a break)."""
        armed_safety.disarm("reset")
        armed_safety.arm("no deadman")
        assert armed_safety.armed is True
        armed_safety.disarm("done")
        assert armed_safety.armed is False
