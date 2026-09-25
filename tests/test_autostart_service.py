"""Autostart service: env gate, sanctioned arming, stop-now consumption."""

import os

from app.services import autostart_service as module
from app.services.autostart_service import (
    consume_stop_now,
    run_autostart,
)


class _FakeSafety:
    def __init__(self, engaged=False, armed=False, arm_ok=True):
        self._engaged = engaged
        self._armed = armed
        self._arm_ok = arm_ok
        self.arm_reasons = []
        self.disarm_reasons = []

    def is_engaged(self):
        return self._engaged

    def is_armed(self):
        return self._armed

    def try_arm(self, reason=""):
        self.arm_reasons.append(reason)
        if self._arm_ok:
            self._armed = True
            return True, "armed"
        return False, "refused"

    def disarm(self, reason=""):
        self.disarm_reasons.append(reason)
        self._armed = False
        return "disarmed"


class _FakeDemo:
    def __init__(self):
        self.enabled = False
        self.notes = []

    def is_enabled(self):
        return self.enabled

    def set_enabled(self, enabled):
        self.enabled = enabled
        self.notes.append(enabled)
        return "DEMO automation ENABLED (testnet demo account, virtual funds)"


class _FakeNotify:
    def __init__(self):
        self.calls = []

    def notify(self, title, message, level="info"):
        self.calls.append((title, message, level))


def _wire(monkeypatch, tmp_path, safety, demo, notify=None):
    calls = notify or _FakeNotify()
    monkeypatch.setattr(module, "execution_safety_service", safety)
    monkeypatch.setattr(
        module, "STOP_NOW_PATH", tmp_path / "STOP_NOW"
    )
    return calls


def test_run_autostart_arms_and_enables_demo(monkeypatch, tmp_path):
    safety = _FakeSafety()
    demo = _FakeDemo()
    notify = _wire(monkeypatch, tmp_path, safety, demo)
    monkeypatch.setattr(
        "app.services.demo_trading_service.demo_trading_service", demo
    )
    monkeypatch.setattr(
        "app.services.notification_service.notification_service", notify
    )
    # Patch the import inside run_autostart's scope via sys.modules.
    import sys as _sys
    import types as _types

    demo_module = _types.ModuleType("app.services.demo_trading_service")
    demo_module.demo_trading_service = demo
    monkeypatch.setitem(_sys.modules, demo_module.__name__, demo_module)

    note = run_autostart()

    assert safety.arm_reasons == ["scheduled autostart"]
    assert demo.enabled is True
    assert notify.calls and notify.calls[0][0] == "AEGIS AUTOSTART"
    assert "armed ok" in note


def test_autostart_refuses_when_kill_switch_engaged(monkeypatch, tmp_path):
    safety = _FakeSafety(engaged=True)
    demo = _FakeDemo()
    notify = _wire(monkeypatch, tmp_path, safety, demo)
    monkeypatch.setattr(
        "app.services.notification_service.notification_service", notify
    )

    note = run_autostart()

    assert safety.arm_reasons == []  # never even tried to arm
    assert demo.enabled is False
    assert "kill switch" in note


def test_autostart_reports_arm_refusal(monkeypatch, tmp_path):
    safety = _FakeSafety(arm_ok=False)
    demo = _FakeDemo()
    notify = _wire(monkeypatch, tmp_path, safety, demo)
    monkeypatch.setattr(
        "app.services.notification_service.notification_service", notify
    )

    note = run_autostart()

    assert demo.enabled is False
    assert note == "refused"


def test_consume_stop_now_reads_once_and_deletes(monkeypatch, tmp_path):
    _wire(monkeypatch, tmp_path, _FakeSafety(), _FakeDemo())
    path = tmp_path / "STOP_NOW"

    assert consume_stop_now() is False  # absent
    path.write_text("", encoding="utf-8")
    assert consume_stop_now() is True  # present -> True
    assert consume_stop_now() is False  # consumed


def test_check_stop_now_closes_the_window(monkeypatch, tmp_path):
    from app.services.autostart_service import check_stop_now

    _wire(monkeypatch, tmp_path, _FakeSafety(), _FakeDemo())
    closed = []

    class _Window:
        def close(self):
            closed.append(True)

    window = _Window()
    check_stop_now(window)
    assert closed == []  # no file

    (tmp_path / "STOP_NOW").write_text("", encoding="utf-8")
    check_stop_now(window)
    assert closed == [True]  # graceful close requested
