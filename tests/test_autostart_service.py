"""Autostart service: env gate, sanctioned arming, stop-now consumption,
keepalive heartbeat, and the in-app daily maintenance gate."""

import json

from app.services import autostart_service as module
from app.services.autostart_service import (
    consume_stop_now,
    maybe_daily_maintenance,
    run_autostart,
    write_heartbeat,
)


class _FakeSafety:
    def __init__(self, engaged=False, armed=False, arm_ok=True):
        self._engaged = engaged
        self._armed = armed
        self._arm_ok = arm_ok
        self.arm_reasons = []
        self.arm_sweep_flags = []

    def is_engaged(self):
        return self._engaged

    def is_armed(self):
        return self._armed

    def try_arm(self, reason="", *, startup_sweep=False):
        self.arm_reasons.append(reason)
        self.arm_sweep_flags.append(startup_sweep)
        if self._arm_ok:
            self._armed = True
            return True, "armed"
        return False, "refused"

    def disarm(self, reason=""):
        self._armed = False
        return "disarmed"


class _FakeDemo:
    def __init__(self):
        self.enabled = False

    def is_enabled(self):
        return self.enabled

    def set_enabled(self, enabled):
        self.enabled = enabled
        return "DEMO automation ENABLED (testnet demo account, virtual funds)"


class _FakeModes:
    def __init__(self):
        self.mode = "ANALYSIS"

    def current(self):
        return self.mode

    def set(self, mode):
        self.mode = mode


class _FakePaper:
    def __init__(self):
        self.automation = False

    def automation_enabled(self):
        return self.automation

    def set_automation(self, enabled):
        self.automation = enabled


class _FakeNotify:
    def __init__(self):
        self.calls = []

    def notify(self, title, message, level="info"):
        self.calls.append((title, message, level))


def _wire(monkeypatch, tmp_path, safety=None, demo=None):
    notify = _FakeNotify()
    monkeypatch.setattr(
        module, "execution_safety_service", safety or _FakeSafety()
    )
    monkeypatch.setattr(module, "STOP_NOW_PATH", tmp_path / "STOP_NOW")
    monkeypatch.setattr(
        module, "HEARTBEAT_PATH", tmp_path / "app_heartbeat.json"
    )
    monkeypatch.setattr(
        module, "MAINTENANCE_STATE", tmp_path / "last_maintenance_date.txt"
    )
    monkeypatch.setattr(
        "app.services.notification_service.notification_service", notify
    )
    import sys as _sys
    import types as _types

    demo_module = _types.ModuleType("app.services.demo_trading_service")
    demo_module.demo_trading_service = demo or _FakeDemo()
    monkeypatch.setitem(_sys.modules, demo_module.__name__, demo_module)
    return notify


def _wire_paper(monkeypatch, modes, paper):
    import sys as _sys
    import types as _types

    mode_module = _types.ModuleType("app.services.trade_mode_service")
    mode_module.execution_mode_service = modes
    monkeypatch.setitem(_sys.modules, mode_module.__name__, mode_module)

    paper_module = _types.ModuleType("app.services.paper_trading_service")
    paper_module.paper_trading_service = paper
    monkeypatch.setitem(_sys.modules, paper_module.__name__, paper_module)


def test_run_autostart_arms_and_enables_demo(monkeypatch, tmp_path):
    safety = _FakeSafety()
    demo = _FakeDemo()
    notify = _wire(monkeypatch, tmp_path, safety, demo)

    note = run_autostart()

    assert safety.arm_reasons == ["scheduled autostart"]
    # The relaunch path is the one that must sweep orphans a dead
    # process left (Phase-12 Step C): autostart always asks for it.
    assert safety.arm_sweep_flags == [True]
    assert demo.enabled is True
    assert notify.calls and notify.calls[0][0] == "AEGIS AUTOSTART"
    assert "armed ok" in note


def test_always_on_enables_paper_automation(monkeypatch, tmp_path):
    safety = _FakeSafety()
    demo = _FakeDemo()
    modes = _FakeModes()
    paper = _FakePaper()
    _wire(monkeypatch, tmp_path, safety, demo)
    _wire_paper(monkeypatch, modes, paper)
    monkeypatch.setenv(module.ALWAYS_ON_ENV, "1")

    note = run_autostart()

    assert modes.mode == "PAPER"
    assert paper.automation is True
    assert "paper automation ON" in note


def test_human_run_app_never_enters_always_on(monkeypatch, tmp_path):
    safety = _FakeSafety()
    demo = _FakeDemo()
    modes = _FakeModes()
    paper = _FakePaper()
    _wire(monkeypatch, tmp_path, safety, demo)
    _wire_paper(monkeypatch, modes, paper)
    monkeypatch.delenv(module.ALWAYS_ON_ENV, raising=False)

    run_autostart()

    assert modes.mode == "ANALYSIS"  # untouched
    assert paper.automation is False  # untouched


def test_autostart_refuses_when_kill_switch_engaged(monkeypatch, tmp_path):
    safety = _FakeSafety(engaged=True)
    demo = _FakeDemo()
    notify = _wire(monkeypatch, tmp_path, safety, demo)

    note = run_autostart()

    assert safety.arm_reasons == []
    assert demo.enabled is False
    assert "kill switch" in note


def test_autostart_reports_arm_refusal(monkeypatch, tmp_path):
    safety = _FakeSafety(arm_ok=False)
    demo = _FakeDemo()
    notify = _wire(monkeypatch, tmp_path, safety, demo)

    note = run_autostart()

    assert demo.enabled is False
    assert note == "refused"


def test_consume_stop_now_reads_once_and_deletes(monkeypatch, tmp_path):
    _wire(monkeypatch, tmp_path)
    path = tmp_path / "STOP_NOW"

    assert consume_stop_now() is False
    path.write_text("", encoding="utf-8")
    assert consume_stop_now() is True
    assert consume_stop_now() is False


def test_check_stop_now_closes_the_window(monkeypatch, tmp_path):
    from app.services.autostart_service import check_stop_now

    _wire(monkeypatch, tmp_path)
    closed = []

    class _Window:
        def close(self):
            closed.append(True)

    window = _Window()
    check_stop_now(window)
    assert closed == []

    (tmp_path / "STOP_NOW").write_text("", encoding="utf-8")
    check_stop_now(window)
    assert closed == [True]


def test_heartbeat_writes_pid_and_timestamp(monkeypatch, tmp_path):
    import os

    _wire(monkeypatch, tmp_path)

    write_heartbeat()

    payload = json.loads(
        (tmp_path / "app_heartbeat.json").read_text(encoding="utf-8")
    )
    assert payload["pid"] == os.getpid()
    assert "T" in payload["at"]


def test_maintenance_runs_once_per_day(monkeypatch, tmp_path):
    calls = []

    # Patched at the SEAM the tick calls, not via sys.modules. The
    # previous version injected a fake `app.services.nightly_learning`
    # and relied on `_run_nightly_pass`'s lazy `from ... import ...`
    # picking it up. That works standalone but is unreliable under
    # pytest, where the real module may already be imported and the
    # resolution order is not guaranteed. The unit under test is the
    # date gate and the once-a-day scheduling, not the import
    # mechanics of the pass itself.
    def _fake_pass(today):
        calls.append(today)
        # The real pass stamps the completion marker, and that marker
        # is what suppresses a second run today. Without reproducing it
        # the "once per day" half of the assertion is untestable at
        # this seam -- the tick has nothing to suppress.
        module.MAINTENANCE_STATE.parent.mkdir(parents=True, exist_ok=True)
        module.MAINTENANCE_STATE.write_text(today, encoding="utf-8")

    _wire(monkeypatch, tmp_path)
    monkeypatch.setattr(module, "_run_nightly_pass", _fake_pass)

    # Force the clock past the maintenance window by patching the
    # module's datetime reference (datetime itself is immutable).
    from datetime import datetime

    real_datetime = module.datetime
    late = real_datetime.now().replace(hour=23, minute=59)

    class _Shifted(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return late

    monkeypatch.setattr(module, "MAINTENANCE_HOUR", 1)
    monkeypatch.setattr(module, "datetime", _Shifted)

    def _drain():
        """Join the thread the tick spawned before observing it.

        2026-10-03: the heavy pass moved OFF the GUI thread so the
        event loop stops freezing, which makes two things about this
        test stale:

          * the tick now returns None instead of the pass's summary --
            it only SCHEDULES the work, so the old
            `== {"ok": True}` assertion was asserting on a synchronous
            design that no longer exists;
          * `calls` is written by another thread, so reading it
            immediately is a race.

        Both properties are still verified; against the asynchronous
        contract the docstring describes.
        """
        import threading

        for thread in threading.enumerate():
            if thread.name == "nightly-learning":
                thread.join(timeout=10)
        # A tick that scheduled nothing must not have left a thread
        # behind, so also give a spawn a moment to appear.
        deadline = __import__("time").monotonic() + 2
        while not calls and __import__("time").monotonic() < deadline:
            __import__("time").sleep(0.01)

    maybe_daily_maintenance()
    _drain()
    assert len(calls) == 1, "the nightly pass was not scheduled"
    assert (tmp_path / "last_maintenance_date.txt").exists(), (
        "the pass did not stamp its completion marker"
    )

    # Second call the same day: suppressed.
    maybe_daily_maintenance()
    _drain()
    assert len(calls) == 1, "the pass ran twice on the same local day"


def test_maintenance_skips_before_the_window(monkeypatch, tmp_path):
    _wire(monkeypatch, tmp_path)
    from datetime import datetime

    real_datetime = module.datetime
    early = real_datetime.now().replace(hour=0, minute=0)

    class _Early(real_datetime):
        @classmethod
        def now(cls, tz=None):
            return early

    monkeypatch.setattr(module, "datetime", _Early)

    assert maybe_daily_maintenance() is None
