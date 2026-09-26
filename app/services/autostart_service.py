"""Scheduled-uptime autostart (docs/DATA_ACCRUAL_PLAN.md lever 1).

When the operator's scheduled task launches AEGIS with
AEGIS_AUTOSTART=1 (the operator set it in the .bat — the app never
sets it for itself, and AEGIS_EXEC_ARMED=1 must ALSO have been set by
that same task), this service drives the same sanctioned gates the
toolbar buttons use:

    try_arm()  ->  demo_trading_service.set_enabled(True)

With AEGIS_ALWAYS_ON=1 (the keepalive layer, 2026-09-25) the same
launch also puts the app in PAPER execution mode with paper automation
enabled — more paper-trade accrual, per the operator's standing
request — and writes the heartbeat file the keepalive watchdog reads.

The safety model is unchanged: the kill switch overrides everything,
set_enabled() refuses while disarmed, and every attempt is notified.
Without AEGIS_AUTOSTART nothing happens — a human-run app behaves
exactly as before.

Stop-now polling (the scheduled STOP task's counterpart): the stop
.bat touches data/execution/STOP_NOW; a QTimer in the terminal checks
it every 30s and closes the app gracefully — which also runs the
nightly-learning shutdown hook, so evidence stays current. The file
is consumed on read.
"""

import json
import os
from datetime import datetime, timezone

from app.services.execution_safety_service import execution_safety_service
from core.paths import DATA_DIR

AUTOSTART_ENV = "AEGIS_AUTOSTART"
ALWAYS_ON_ENV = "AEGIS_ALWAYS_ON"
HEARTBEAT_PATH = DATA_DIR / "execution" / "app_heartbeat.json"
HEARTBEAT_INTERVAL_MS = 60_000
STOP_NOW_PATH = DATA_DIR / "execution" / "STOP_NOW"
STOP_POLL_MS = 30_000
MAINTENANCE_HOUR = 1  # 01:45 local: the old AEGIS_RoundSummary slot
MAINTENANCE_MINUTE = 45
MAINTENANCE_STATE = DATA_DIR / "learning" / "last_maintenance_date.txt"

# Session start (first import of this module = app process start). The
# heartbeat carries it so the uptime dashboard can show a real
# session-runtime clock, not just heartbeat age.
_SESSION_START = datetime.now(timezone.utc)


def autostart_requested():
    """True only when the launcher's environment asked for autostart."""
    return os.environ.get(AUTOSTART_ENV, "").strip() == "1"


def run_autostart():
    """Arm + enable demo automation via the sanctioned services.

    With AEGIS_ALWAYS_ON=1 also switches execution mode to PAPER and
    enables paper automation — the keepalive layer's paper-accrual
    mode. Returns a human-readable note; never raises.
    """
    from app.services.notification_service import notification_service

    try:
        if execution_safety_service.is_engaged():
            note = (
                "autostart skipped: kill switch engaged "
                "(delete data/execution/KILL_SWITCH to re-enable)"
            )
            notification_service.notify("AEGIS AUTOSTART", note, "warning")
            return note

        armed, arm_note = execution_safety_service.try_arm(
            "scheduled autostart"
        )
        if not armed:
            notification_service.notify("AEGIS AUTOSTART", arm_note, "warning")
            return arm_note

        from app.services.demo_trading_service import demo_trading_service

        demo_note = demo_trading_service.set_enabled(True)
        notes = [
            f"armed ok; demo: {demo_note.splitlines()[0] if demo_note else 'on'}"
        ]

        if always_on_requested():
            paper_note = _enable_paper_automation()
            notes.append(paper_note)

        note = "; ".join(notes)
        notification_service.notify("AEGIS AUTOSTART", note, "info")
        return note
    except Exception as error:  # noqa: BLE001 - startup must not die
        note = f"autostart failed: {error}"
        try:
            notification_service.notify(
                "AEGIS AUTOSTART", note, "error"
            )
        except Exception:  # noqa: BLE001
            pass
        return note


def always_on_requested():
    """True when the launcher asked for the keepalive paper-accrual mode."""
    return os.environ.get(ALWAYS_ON_ENV, "").strip() == "1"


def _enable_paper_automation():
    """PAPER mode + paper automation, via the sanctioned services.

    Same gates the toolbar drives: execution_mode_service.set('PAPER')
    then paper_trading_service.set_automation(True). Paper automation
    itself re-checks the mode and the loss-streak/fee-budget guards on
    every tick, so this only opens the gate the guards already police.
    """
    from app.services.trade_mode_service import execution_mode_service
    from app.services.paper_trading_service import paper_trading_service

    if execution_mode_service.current() != "PAPER":
        execution_mode_service.set("PAPER")
    if not paper_trading_service.automation_enabled():
        paper_trading_service.set_automation(True)
        return "paper automation ON"
    return "paper automation already on"


def consume_stop_now():
    """True when the stop-now file existed (and deletes it)."""
    try:
        if STOP_NOW_PATH.exists():
            STOP_NOW_PATH.unlink()
            return True
    except OSError:
        return False
    return False


def check_stop_now(window):
    """Timer callback: close the window gracefully on the stop file.

    Graceful close is the point: aboutToQuit fires the nightly
    learning pass, so scheduled uptimes end with fresh evidence.
    """
    if consume_stop_now():
        try:
            window.close()
        except Exception:  # noqa: BLE001 - a dead window is still exiting
            pass


def maybe_daily_maintenance():
    """Run the nightly-learning pass once per local day, in-app.

    With the keepalive layer the app can run for days without a
    graceful stop, and the evidence chain (ingest, train, drift,
    decay, bayes) only ran on shutdown. Once past 01:45 each day —
    and not already run today — it fires in-process. Best-effort.
    """
    try:
        now = datetime.now()
        today = now.date().isoformat()
        if (now.hour, now.minute) < (MAINTENANCE_HOUR, MAINTENANCE_MINUTE):
            return None
        try:
            if MAINTENANCE_STATE.read_text(encoding="utf-8").strip() == today:
                return None  # already ran today
        except OSError:
            pass
        from app.services.nightly_learning import run_nightly_learning

        summary = run_nightly_learning()
        MAINTENANCE_STATE.parent.mkdir(parents=True, exist_ok=True)
        MAINTENANCE_STATE.write_text(today, encoding="utf-8")
        return summary
    except Exception as error:  # noqa: BLE001 - never break the tick
        print("[MAINTENANCE]", error)
        return None


def write_heartbeat():
    """Stamp the keepalive heartbeat file (the watchdog's liveness
    signal). Best-effort: a failed write must never touch the tick."""
    try:
        HEARTBEAT_PATH.parent.mkdir(parents=True, exist_ok=True)
        HEARTBEAT_PATH.write_text(
            json.dumps(
                {
                    "at": datetime.now(timezone.utc).isoformat(
                        timespec="seconds"
                    ),
                    "started_at": _SESSION_START.isoformat(
                        timespec="seconds"
                    ),
                    "pid": os.getpid(),
                }
            ),
            encoding="utf-8",
        )
    except OSError:
        pass


def install_stop_poller(window):
    """Start the stop-now poller + heartbeat writer on the GUI thread.

    One timer owns both: the heartbeat (60 s) tells the keepalive
    watchdog the app is alive; the stop check (30 s) honors the
    scheduled stop. Best-effort throughout.
    """
    try:
        from PySide6.QtCore import QTimer

        write_heartbeat()
        timer = QTimer(window)
        timer.setInterval(STOP_POLL_MS)
        timer.timeout.connect(lambda: check_stop_now(window))
        timer.timeout.connect(write_heartbeat)
        timer.timeout.connect(maybe_daily_maintenance)
        timer.start()
        return timer
    except Exception:  # noqa: BLE001 - headless contexts have no timer
        return None
