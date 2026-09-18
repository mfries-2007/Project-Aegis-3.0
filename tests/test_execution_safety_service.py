"""Tests for the app-facing execution safety service (kill switch UI)."""

import pytest

import execution.safety as safety_module
from app.services import execution_safety_service as service_module
from app.services.execution_safety_service import ExecutionSafetyService


@pytest.fixture()
def isolated(tmp_path, monkeypatch):
    """Redirect kill-switch path and arm env; fresh service per test."""
    fake = tmp_path / "KILL_SWITCH"
    monkeypatch.setattr(safety_module, "KILL_SWITCH_PATH", fake)
    monkeypatch.setattr(service_module, "execution_safety_service",
                        ExecutionSafetyService())
    return fake


def test_engage_touches_file_and_reports(isolated):
    service = service_module.execution_safety_service
    note = service.engage_kill_switch(reason="test")
    assert isolated.exists()
    assert "ENGAGED" in note
    assert service.is_engaged() is True


def test_engage_without_arming_skips_cancel_all(isolated):
    service = service_module.execution_safety_service
    note = service.engage_kill_switch(reason="test")
    assert "not attempted" in note
    assert service.is_armed() is False


def test_engage_under_arming_sends_cancel_all(isolated, monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = service_module.execution_safety_service
    service.try_arm("test")

    class FakeManager:
        def __init__(self):
            self.cancel_all_calls = []

        def cancel_all(self, symbol=None, context=None):
            self.cancel_all_calls.append(symbol)

    manager = FakeManager()
    service.set_manager(manager)
    note = service.engage_kill_switch(reason="test")
    assert manager.cancel_all_calls == [None]  # cancel every mapped symbol
    assert "cancel-all sent" in note


def test_engage_reports_cancel_all_failure(isolated, monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = service_module.execution_safety_service
    service.try_arm("test")

    class ExplodingManager:
        def cancel_all(self, symbol=None, context=None):
            raise RuntimeError("network dead")

    service.set_manager(ExplodingManager())
    note = service.engage_kill_switch(reason="test")
    assert "cancel-all failed" in note
    assert service.is_engaged() is True  # the file is still written


def test_arm_refused_without_env(isolated, monkeypatch):
    monkeypatch.delenv("AEGIS_EXEC_ARMED", raising=False)
    service = service_module.execution_safety_service
    ok, message = service.try_arm("no env")
    assert ok is False
    assert "AEGIS_EXEC_ARMED" in message


def test_status_note_after_engage(isolated):
    service = service_module.execution_safety_service
    service.engage_kill_switch(reason="test")
    assert "KILL_SWITCH" in service.status_note()
