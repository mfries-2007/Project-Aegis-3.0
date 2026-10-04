"""Automatic halting on a hung engine, and the three states it must not.

A kill switch that only a human can pull is a panic button, not a
safety control: the failure it exists for is the one where nobody is
watching. `watchdog.evaluate()` has always detected a hung tick -- a
tick that blew past HUNG_AFTER_SECONDS -- but only ever logged it.

So the machine halts on HUNG and ONLY on HUNG. The exclusions are the
point of this file:

  DEAD is not auto-engaged. The process is gone, so a halt accomplishes
  nothing, and nothing in this codebase ever deletes KILL_SWITCH. An
  auto-engage on DEAD would leave a file that blocks every order after
  the next restart until a human removes it.

  NO_TRADES is not auto-engaged because it is not a fault. No trades is
  the normal state of a quiet market.

  OK is obviously not.

And an auto-engage never self-clears, because re-arming while the fault
that triggered it is still present is worse than staying stopped.
"""

import pytest

from core import watchdog
from core import watchdog_alert


@pytest.fixture(autouse=True)
def _reset():
    """The auto-engage latch is module state by design."""
    watchdog.reset_auto_engage()
    yield
    watchdog.reset_auto_engage()


def _report(status, detail="detail"):
    return {"status": status, "detail": detail}


class TestOnlyHungHalts:
    def test_hung_engages(self):
        calls = []

        note = watchdog.engage_kill_switch_on_hung(
            _report(watchdog.HUNG, "last tick took 300s"),
            engage=lambda reason=None: calls.append(reason) or "ENGAGED",
        )
        assert note == "ENGAGED"
        assert len(calls) == 1

    @pytest.mark.parametrize("status", ["DEAD", "NO_TRADES", "OK"])
    def test_other_statuses_do_not_engage(self, status):
        calls = []

        note = watchdog.engage_kill_switch_on_hung(
            _report(status), engage=lambda reason=None: calls.append(status)
        )
        assert note is None
        assert calls == [], (
            f"{status} engaged the kill switch; see the module comment "
            f"for why each of these is excluded"
        )

    def test_dead_specifically_must_not_write_a_sticky_file(self):
        """The restart footgun, asserted directly. DEAD means the
        process is gone; a file nothing clears would outlive it."""
        assert watchdog.DEAD not in watchdog.AUTO_ENGAGE_STATUSES

    def test_no_trades_must_not_halt_a_quiet_market(self):
        assert watchdog.NO_TRADES not in watchdog.AUTO_ENGAGE_STATUSES

    def test_an_unknown_status_does_not_engage(self):
        assert watchdog.engage_kill_switch_on_hung(
            _report("SOMETHING_NEW"), engage=lambda reason=None: "ENGAGED"
        ) is None


class TestItLatchesAndNeverClears:
    def test_repeated_hung_engages_only_once(self):
        """A wedged-but-alive tick would otherwise re-write the file on
        every poll."""
        calls = []
        engage = lambda reason=None: calls.append(reason) or "ENGAGED"

        watchdog.engage_kill_switch_on_hung(_report(watchdog.HUNG), engage=engage)
        watchdog.engage_kill_switch_on_hung(_report(watchdog.HUNG), engage=engage)
        watchdog.engage_kill_switch_on_hung(_report(watchdog.HUNG), engage=engage)
        assert len(calls) == 1

    def test_the_latch_survives_a_recovery_and_a_re_hang(self):
        """Recovery must NOT re-arm: the fault that caused the halt has
        not been shown to be fixed by the heartbeat going quiet again."""
        calls = []
        engage = lambda reason=None: calls.append(reason) or "ENGAGED"

        watchdog.engage_kill_switch_on_hung(_report(watchdog.HUNG), engage=engage)
        watchdog.engage_kill_switch_on_hung(_report(watchdog.OK), engage=engage)
        watchdog.engage_kill_switch_on_hung(_report(watchdog.HUNG), engage=engage)
        assert len(calls) == 1, (
            "the halt was re-armed after a recovery, which re-enables "
            "trading without anyone having fixed the original fault"
        )

    def test_there_is_no_auto_clear_anywhere(self):
        """Grep-shaped assertion: nothing in the package may delete the
        kill-switch file. A machine that clears its own halt cannot be
        trusted to set one."""
        import pathlib

        root = pathlib.Path(__file__).resolve().parent.parent
        offenders = []
        for path in root.rglob("*.py"):
            parts = {"worktree", ".kronos_env", "site-packages", "build",
                     "_internal", ".git"}
            if parts & set(path.parts):
                continue
            try:
                text = path.read_text(encoding="utf-8-sig", errors="ignore")
            except OSError:
                continue
            if "KILL_SWITCH" not in text:
                continue
            for line in text.splitlines():
                if "KILL_SWITCH" not in line:
                    continue
                if any(
                    verb in line
                    for verb in ("unlink", "os.remove", "rmtree", "remove(")
                ):
                    offenders.append(f"{path.name}: {line.strip()[:70]}")
        assert not offenders, (
            "something deletes the kill-switch file, so an auto-halt "
            f"would not stick: {offenders}"
        )


class TestFailsSafe:
    def test_a_raising_engage_does_not_propagate(self):
        """The poller must survive a failed halt -- otherwise the one
        component positioned to report the fault dies with it."""
        def boom(reason=None):
            raise RuntimeError("cannot write kill switch")

        note = watchdog.engage_kill_switch_on_hung(
            _report(watchdog.HUNG), engage=boom
        )
        assert note is not None and "AUTO-HALT FAILED" in note

    def test_a_failed_halt_does_not_latch(self):
        """Otherwise a transient write failure would permanently
        suppress every future halt attempt."""
        def boom(reason=None):
            raise RuntimeError("disk full")

        watchdog.engage_kill_switch_on_hung(_report(watchdog.HUNG), engage=boom)
        calls = []
        watchdog.engage_kill_switch_on_hung(
            _report(watchdog.HUNG),
            engage=lambda reason=None: calls.append(reason) or "ENGAGED",
        )
        assert len(calls) == 1, (
            "a failed halt latched, so the next hang would not be halted"
        )

    def test_a_malformed_report_is_ignored(self):
        assert watchdog.engage_kill_switch_on_hung({}, engage=lambda **k: "X") is None
        assert watchdog.engage_kill_switch_on_hung(
            None, engage=lambda **k: "X"
        ) is None


class TestWiredIntoTheAlertPath:
    def test_alert_halts_on_hung(self, tmp_path, monkeypatch):
        calls = []
        monkeypatch.setattr(
            watchdog, "_auto_engaged", False, raising=False
        )
        monkeypatch.setattr(
            "app.services.execution_safety_service."
            "execution_safety_service.engage_kill_switch",
            lambda reason=None: calls.append(reason) or "ENGAGED",
        )
        result = watchdog_alert.alert(
            _report(watchdog.HUNG, "last tick took 300s"),
            state_path=tmp_path / "state.json",
        )
        assert result["halted"] is True
        assert calls, "the alert path did not halt on HUNG"

    def test_alert_does_not_halt_on_dead_or_no_trades(
        self, tmp_path, monkeypatch
    ):
        calls = []
        monkeypatch.setattr(watchdog, "_auto_engaged", False, raising=False)
        monkeypatch.setattr(
            "app.services.execution_safety_service."
            "execution_safety_service.engage_kill_switch",
            lambda reason=None: calls.append(reason) or "ENGAGED",
        )
        for status in (watchdog.DEAD, watchdog.NO_TRADES, watchdog.OK):
            result = watchdog_alert.alert(
                _report(status),
                state_path=tmp_path / f"state-{status}.json",
            )
            assert result["halted"] is False, f"{status} halted"
        assert calls == []

    def test_alert_never_raises_when_the_halt_fails(self, tmp_path,
                                                    monkeypatch):
        def boom(reason=None):
            raise RuntimeError("nope")

        monkeypatch.setattr(watchdog, "_auto_engaged", False, raising=False)
        monkeypatch.setattr(
            "app.services.execution_safety_service."
            "execution_safety_service.engage_kill_switch",
            boom,
        )
        result = watchdog_alert.alert(
            _report(watchdog.HUNG), state_path=tmp_path / "s.json"
        )
        assert "AUTO-HALT FAILED" in result["halt_note"]


class TestEvaluateStaysPure:
    def test_evaluate_does_not_engage_anything(self, tmp_path, monkeypatch):
        """evaluate() is documented as pure and its tests depend on it.
        The halt must stay in the separate, side-effecting step."""
        import time as _time

        monkeypatch.setattr(
            "app.services.execution_safety_service."
            "execution_safety_service.engage_kill_switch",
            lambda reason=None: pytest.fail("evaluate() engaged the switch"),
        )
        path = tmp_path / "hb.json"
        path.write_text(
            '{"at": %f, "last_tick_seconds": 999}' % (_time.time(),),
            encoding="utf-8",
        )
        report = watchdog.evaluate(heartbeat_path=path)
        assert report["status"] == watchdog.HUNG