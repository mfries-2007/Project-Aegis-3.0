"""Scheduled-uptime autostart (docs/DATA_ACCRUAL_PLAN.md lever 1).

When the operator's scheduled task launches AEGIS with
AEGIS_AUTOSTART=1 (the operator set it in the .bat — the app never
sets it for itself, and AEGIS_EXEC_ARMED=1 must ALSO have been set by
that same task), this service drives the same sanctioned gates the
toolbar buttons use:

    try_arm()  ->  demo_trading_service.set_enabled(True)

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

import os

from app.services.execution_safety_service import execution_safety_service
from core.paths import DATA_DIR

AUTOSTART_ENV = "AEGIS_AUTOSTART"
STOP_NOW_PATH = DATA_DIR / "execution" / "STOP_NOW"
STOP_POLL_MS = 30_000


def autostart_requested():
    """True only when the launcher's environment asked for autostart."""
    return os.environ.get(AUTOSTART_ENV, "").strip() == "1"


def run_autostart():
    """Arm + enable demo automation via the sanctioned services.

    Returns a human-readable note for the notification; never raises.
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
        note = f"armed ok; demo: {demo_note.splitlines()[0] if demo_note else 'on'}"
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


def install_stop_poller(window):
    """Start the stop-now poller on the GUI thread. Best-effort."""
    try:
        from PySide6.QtCore import QTimer

        timer = QTimer(window)
        timer.setInterval(STOP_POLL_MS)
        timer.timeout.connect(lambda: check_stop_now(window))
        timer.start()
        return timer
    except Exception:  # noqa: BLE001 - headless contexts have no timer
        return None
