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
        if self.fail_acks and path.endswith("/ack"):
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
    assert ("POST", "/v2/heartbeats", {"heartbeat_interval": 30}) in client.calls

    switch.acknowledge()
    assert switch.state == "protected"
    assert switch.last_ack_at is not None
    assert ("POST", "/v2/heartbeats/ack", {}) in client.calls

    status = switch.status()
    assert status["heartbeats"] == []
    assert ("GET", "/v2/heartbeats", None) in client.calls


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
    acks = [c for c in client.calls if c[1].endswith("/ack")]
    assert len(acks) >= 1
    switch.stop(notify_exchange=True)
    assert switch.state == "stopped"
    deletes = [c for c in client.calls if c[0] == "DELETE"]
    assert deletes and deletes[0][1] == "/v2/heartbeats"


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
    assert any(c[1] == "/v2/heartbeats" for c in client.calls)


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
