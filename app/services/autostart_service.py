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
import threading
from pathlib import Path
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
            "scheduled autostart", startup_sweep=True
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


BOOT_MODE_ENV = "AEGIS_BOOT_EXECUTION_MODE"


def boot_execution_mode():
    """The execution mode this process should boot into, or None.

    Execution mode is in-memory only (trade_mode_service holds a plain
    attribute), so every process otherwise starts in ANALYSIS and needs
    a human to click the dropdown before it will trade anything. For a
    hands-off accrual machine that is fatal: the window opens, nobody
    is there to arm it, and the day accrues nothing.

    This is what lets two unattended instances run side by side - one
    PAPER, one DEMO - each booting straight into its own mode through
    the same sanctioned service the toolbar uses. It arms nothing the
    toolbar would not arm; it only removes the click.
    """
    mode = os.environ.get(BOOT_MODE_ENV, "").strip().upper()
    return mode if mode in ("ANALYSIS", "PAPER", "DEMO") else None


def apply_boot_execution_mode():
    """Boot into AEGIS_BOOT_EXECUTION_MODE and arm that mode's automation.

    Runs the pre-mortem boot health gate first (docs/PREMORTEM_XRP_REAL_MONEY_2026_10_08.md
    §five checks worth wiring first): the five cheapest checks that catch the most money for
    the least work. The gate is non-blocking by default — it prints a one-line verdict
    and returns per-check results — but quarantine>0 and margin_cap>25% hard-fail the boot
    because those are lost-money and blown-account conditions respectively.

    Returns a note, or None when no boot mode was requested. Never
    raises: a failure here must leave the app usable, just unarmed.
    """
    mode = boot_execution_mode()
    if mode is None:
        return None
    try:
        # ---- pre-mortem boot health gate ----
        from app.services.boot_health_gate import run_boot_health_gate

        gate = run_boot_health_gate()
        if gate.get("hard_fail"):
            reason = gate.get("hard_fail_reason", "boot health gate failed")
            print()
            print("=" * 60)
            print("[BOOT HEALTH GATE] HARD FAIL:", reason)
            print("=" * 60)
            print()
            import sys
            print("[BOOT] hard-fail boot — exiting to keep the operator from running with a quarantined position.")
            sys.exit(1)

        if execution_safety_service.is_engaged():
            return (
                f"boot mode {mode} NOT applied: kill switch engaged"
            )

        from app.services.trade_mode_service import execution_mode_service

        if execution_mode_service.current() != mode:
            execution_mode_service.set(mode)

        if mode == "PAPER":
            from app.services.paper_trading_service import (
                paper_trading_service,
            )

            paper_trading_service.set_automation(True)
            return "boot mode PAPER + paper automation ON"
        if mode == "DEMO":
            from app.services.demo_trading_service import (
                demo_trading_service,
            )

            demo_trading_service.set_enabled(True)
            return "boot mode DEMO + demo automation ON"
        return f"boot mode {mode} (no automation to arm)"
    except Exception as error:  # noqa: BLE001 - never block startup
        print("[BOOT MODE] failed:", error)
        return f"boot mode {mode} failed: {error}"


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


def _run_nightly_pass(today):
    """Run the nightly-learning chain in a SEPARATE PROCESS.

    It ran as a daemon thread until 2026-11-13, and the measured cost was a
    12.5-minute freeze of the trading loop: the heartbeat sat at 07:12:51 and
    the decision stream stopped at 07:12:31 until the watchdog relaunched the
    app at 07:25:12. The chain is CPU-bound pandas/sklearn, and a thread shares
    the app's interpreter -- the GIL is only handed over between bytecode
    switches, so the tick loop (also Python) ran only in the gaps while joblib
    helpers competed inside the same process.

    A subprocess has its own interpreter: the trading loop keeps its GIL and
    the OS scheduler shares the cores, so a five-minute training pass costs
    some throughput, not the heartbeat. The child writes the completion marker
    after a successful pass, so a crashed pass is retried tomorrow instead of
    being silently marked done.
    """
    import subprocess
    import sys

    global _MAINTENANCE_PROCESS

    env = dict(os.environ)
    env["AEGIS_MAINTENANCE_MARKER"] = today
    try:
        _MAINTENANCE_PROCESS = subprocess.Popen(
            [sys.executable, "-m", "app.services.nightly_learning"],
            cwd=str(Path(__file__).resolve().parents[2]),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
    except Exception as error:  # noqa: BLE001 - never break the tick
        print("[MAINTENANCE]", error)
        return None
    return {"ok": True, "delegated": "subprocess"}


_MAINTENANCE_PROCESS = None


def maybe_daily_maintenance():
    """Run the nightly-learning pass once per local day, in-app.

    With the keepalive layer the app can run for days without a
    graceful stop, and the evidence chain (ingest, train, drift,
    decay, bayes) only ran on shutdown. Once past 01:45 each day —
    and not already run today — it fires in-process. Best-effort.

    2026-10-03: this is invoked from a QTimer on the GUI thread, so the
    whole chain (minutes of ingest, stats, training and report writing)
    used to run with the event loop blocked, freezing the window. The
    date gate below is cheap and stays here; the heavy pass is handed to
    a daemon thread. The completion marker is written only after the pass
    finishes, so a crashed pass is retried tomorrow rather than silently
    marked done.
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
        # IN FLIGHT GUARD (2026-11-13). The marker is only written after the
        # pass finishes, and this runs from a 30 s timer -- measured on the
        # real trigger: the child took ~60 s, so the next tick spawned a
        # SECOND full pass (4 rows in the process list, two chains running at
        # once). The Popen handle is the only state that says "a pass is
        # still running" from the parent side.
        if _MAINTENANCE_PROCESS is not None and _MAINTENANCE_PROCESS.poll() is None:
            return None
        threading.Thread(
            target=_run_nightly_pass,
            args=(today,),
            name="nightly-learning",
            daemon=True,
        ).start()
        return None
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
