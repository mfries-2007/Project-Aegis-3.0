"""Tests for core/watchdog_alert.py — turning watchdog verdicts into alerts.

Two properties matter more than the alerting itself, and both are easy to
get wrong:

1. IT MUST NOT GO SILENT ON A RESTART. `notification_service` dedups in
   memory, and that state dies with the process. An app that restarts
   daily would re-announce the same unresolved outage on every boot, and
   an operator who sees the same alert at every startup learns to ignore
   the channel — right when it starts to matter. So dedup is persisted.

2. IT MUST NEVER RAISE. This is called from the scanner loop. A missing
   tray icon or an unwritable state file must cost an alert, never a
   tick.

The recovery notice is tested too, because an alert that never says "it's
fixed" leaves the operator permanently assuming the system is still down.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import watchdog_alert as wa  # noqa: E402


def _report(status, detail="test detail", **extra):
    base = {
        "status": status,
        "detail": detail,
        "seconds_since_heartbeat": 600.0,
        "last_tick_seconds": 3.0,
        "seconds_since_trade": 3600.0 * 30,
        "pid": 1,
    }
    base.update(extra)
    return base


class TestDedup:
    def test_new_status_alerts_immediately(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        result = wa.alert(_report(wa.NO_TRADES), state_path=state, now=1000)
        assert result["alerted"] is True
        assert len(sent) == 1

    def test_same_status_within_window_stays_quiet(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        wa.alert(_report(wa.NO_TRADES), state_path=state, now=1000)
        result = wa.alert(_report(wa.NO_TRADES), state_path=state, now=1100)
        assert result["alerted"] is False
        assert len(sent) == 1, "a repeat inside the window must be silent"

    def test_same_status_after_window_repeats(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        wa.alert(_report(wa.NO_TRADES), state_path=state, now=1000)
        later = 1000 + wa.REPEAT_AFTER_SECONDS + 10
        wa.alert(_report(wa.NO_TRADES), state_path=state, now=later)
        assert len(sent) == 2, "a long outage must keep saying so"

    def test_dead_repeats_faster_than_idle(self):
        assert wa._repeat_after(wa.DEAD) < wa._repeat_after(wa.NO_TRADES)

    def test_state_survives_a_restart(self, tmp_path, monkeypatch):
        """The whole point: a new process must not re-announce."""
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        wa.alert(_report(wa.DEAD), state_path=state, now=1000)
        # Simulate a restart: brand new process, same state file.
        assert json.loads(state.read_text(encoding="utf-8"))["status"] == wa.DEAD
        result = wa.alert(_report(wa.DEAD), state_path=state, now=1010)
        assert result["alerted"] is False
        assert len(sent) == 1

    def test_status_change_alerts_even_inside_a_window(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        wa.alert(_report(wa.NO_TRADES), state_path=state, now=1000)
        wa.alert(_report(wa.DEAD), state_path=state, now=1001)
        assert len(sent) == 2, "a WORSE status is new information"

    def test_force_bypasses_dedup(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        wa.alert(_report(wa.NO_TRADES), state_path=state, now=1000)
        wa.alert(_report(wa.NO_TRADES), state_path=state, now=1001, force=True)
        assert len(sent) == 2


class TestRecovery:
    def test_recovery_sends_exactly_one_notice(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        wa.alert(_report(wa.DEAD), state_path=state, now=1000)
        wa.alert(_report(wa.OK, "last tick 2s ago"), state_path=state, now=1010)
        wa.alert(_report(wa.OK, "last tick 1s ago"), state_path=state, now=1020)
        assert len(sent) == 2, "one alert plus exactly one recovery notice"
        assert wa.TITLES[wa.OK] in sent[-1][0]

    def test_healthy_with_no_prior_alert_is_silent(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        result = wa.alert(_report(wa.OK), state_path=tmp_path / "s.json")
        assert result["alerted"] is False
        assert sent == [], "a healthy system must not announce itself"


class TestNeverRaises:
    def test_unknown_status_does_not_alert(self, tmp_path, monkeypatch):
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        result = wa.alert(_report("WEIRD"), state_path=tmp_path / "s.json")
        assert result["alerted"] is False
        assert "unknown status" in result["reason"]

    def test_a_raising_backend_is_contained(self, tmp_path, monkeypatch):
        """A failing notification backend must not escape into the scanner.

        Patches the notification SERVICE (what _deliver calls), not
        _deliver itself — the guard under test lives between them.
        """
        import app.services.notification_service as service

        def boom(*_a, **_k):
            raise RuntimeError("no tray on this machine")

        monkeypatch.setattr(service.notification_service, "notify", boom)
        monkeypatch.setattr(service, "install_default_backends", lambda: None)

        delivered, reason = wa._deliver("t", "m", "critical")
        assert delivered is False
        assert "RuntimeError" in reason

    def test_alert_survives_a_raising_backend_end_to_end(self, tmp_path,
                                                          monkeypatch):
        import app.services.notification_service as service

        def boom(*_a, **_k):
            raise RuntimeError("backend down")

        monkeypatch.setattr(service.notification_service, "notify", boom)
        monkeypatch.setattr(service, "install_default_backends", lambda: None)
        # Must return, not raise — this is called from the trading loop.
        result = wa.alert(_report(wa.DEAD), state_path=tmp_path / "s.json")
        assert result["alerted"] is False
        assert result["status"] == wa.DEAD

    def test_corrupt_state_file_still_alerts(self, tmp_path, monkeypatch):
        """Fail toward MORE alerts, never toward silence."""
        sent = []
        monkeypatch.setattr(wa, "_deliver",
                            lambda *a: (sent.append(a) or True, "ok"))
        state = tmp_path / "state.json"
        state.write_text("{ not json", encoding="utf-8")
        result = wa.alert(_report(wa.NO_TRADES), state_path=state)
        assert result["alerted"] is True
        assert len(sent) == 1

    def test_unwritable_state_path_does_not_raise(self, tmp_path, monkeypatch):
        monkeypatch.setattr(wa, "_deliver", lambda *a: (True, "ok"))
        blocked = tmp_path / "file.txt"
        blocked.write_text("x", encoding="utf-8")
        # A directory where a file is expected -> every write fails.
        result = wa.alert(_report(wa.DEAD), state_path=blocked / "sub.json")
        assert result["status"] == wa.DEAD


class TestMessageContent:
    def test_dead_message_names_the_cause(self, tmp_path, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            wa, "_deliver",
            lambda title, message, level: (seen.update(
                {"title": title, "message": message, "level": level}) or True, "ok"),
        )
        wa.alert(_report(wa.DEAD, "no tick for 9.0 min"),
                 state_path=tmp_path / "s.json")
        assert seen["title"] == wa.TITLES[wa.DEAD]
        assert "not ticking" in seen["message"]
        assert seen["level"] == "critical"

    def test_no_trades_message_includes_hours(self, tmp_path, monkeypatch):
        seen = {}
        monkeypatch.setattr(
            wa, "_deliver",
            lambda title, message, level: (seen.update({"m": message}) or True, "ok"),
        )
        wa.alert(_report(wa.NO_TRADES, "last entry 30.0 h ago",
                         seconds_since_trade=108000.0),
                 state_path=tmp_path / "s.json")
        assert "30.0 h" in seen["m"]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit("run with pytest")