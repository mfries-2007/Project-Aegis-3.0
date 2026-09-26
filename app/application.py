import sys

from PySide6.QtWidgets import QApplication

from app.windows.main_window import MainWindow

def run():
    """Create and run the desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)

    # Desktop notifications: log + native tray toasts. Installed before
    # the main window so startup-time events are already routable.
    from app.services.notification_service import (
        install_default_backends,
        notification_service,
    )

    install_default_backends()
    notification_service.notify(
        "AEGIS STARTED",
        "Desktop notifications active",
        "info",
    )

    # Startup safety check: warn loudly if the execution kill switch is
    # already engaged (the file survives restarts by design). Routed
    # through the sanctioned safety service to keep the disconnection
    # guard's allowlist single-holed.
    from app.services.execution_safety_service import execution_safety_service

    if execution_safety_service.is_engaged():
        notification_service.notify(
            "KILL SWITCH ENGAGED",
            "Execution layer is hard-stopped "
            "(data/execution/KILL_SWITCH). Orders refuse until the "
            "file is deleted.",
            "warning",
        )
        print(
            "=" * 60
        )
        print(
            "WARNING: execution kill switch is ENGAGED "
            "(data/execution/KILL_SWITCH exists)."
        )
        print(
            "All order attempts will be refused until the file is "
            "deleted."
        )
        print("=" * 60)
    # Theme system: one owner for every GUI color. Applies the
    # persisted choice (AEGIS Dusk default); the toolbar picker can
    # switch it live.
    from ui.theme import apply_theme

    applied = apply_theme(app)
    print("[THEME]", applied)
    window = MainWindow()

    window.showMaximized()

    # Scheduled-uptime autostart (docs/DATA_ACCRUAL_PLAN.md lever 1):
    # only when the LAUNCHER's environment carried AEGIS_AUTOSTART=1
    # (set by the operator's .bat alongside AEGIS_EXEC_ARMED=1 — the
    # app never arms itself). Drives the same sanctioned gates as the
    # toolbar buttons; without the env var this is a no-op. Also
    # installs the stop-now poller for the scheduled STOP task.
    from app.services.autostart_service import (
        autostart_requested,
        consume_stop_now,
        install_stop_poller,
        run_autostart,
    )

    # A stale STOP_NOW from a previous evening must never close a
    # freshly launched app: consume it before the poller exists.
    consume_stop_now()
    if autostart_requested():
        run_autostart()
    install_stop_poller(window)

    # Always-on rotation scanner (docs/DATA_ACCRUAL_PLAN.md lever 2):
    # rotates symbol x trade_mode pairs through the real analysis
    # pipeline and the SAME automation tick the GUI path uses, so
    # accrual no longer depends on which symbol the GUI has selected.
    # The automation's own gates (cap, arming, kill switch) stay the
    # owners of what actually trades. Runs on the Qt main thread —
    # serialized with the GUI refresh, never overlapping it.
    from PySide6.QtCore import QTimer

    from app.services.always_on_scanner import INTERVAL_SECONDS, scan_once

    # Always-on paper accrual: a MANUAL launch (no autostart env) must
    # still collect paper rows — that was the silent zero-trade bug (the
    # app ran, but nothing was armed, so every scanner tick no-opped).
    # Paper money is virtual: the arming requirement is kept for the
    # DEMO/live layers, NOT for paper automation. The kill switch still
    # overrides everything (scanner + automation both check it), and a
    # scheduled launch arms the full stack exactly as before.
    try:
        from app.services.execution_safety_service import (
            execution_safety_service,
        )

        if not execution_safety_service.is_engaged():
            from app.services.paper_trading_service import (
                paper_trading_service,
            )

            paper_trading_service.set_enabled(True)
            paper_trading_service.set_automation(True)
            # Paper automation does NOT touch the operator's execution
            # mode: the shared ANALYSIS/PAPER/DEMO dropdown owns what the
            # GUI reads and where manual orders go. Forcing PAPER here
            # (the 2026-09-26 attempt) silently broke both — the operator's
            # DEMO selection was clobbered on every restart, so demo
            # positions read the live account, and picking DEMO to see
            # them killed paper accrual (it gated on the shared mode).
            # The scanner's automation gate now owns paper accrual; the
            # kill switch still overrides everything.
            print(
                "[ALWAYS-ON] paper automation enabled for this session "
                "(demo/live still require ARM)"
            )
    except Exception as error:  # noqa: BLE001 - startup must not die
        print("[ALWAYS-ON] paper accrual setup failed:", error)

    _scanner_timer = QTimer(window)
    _scanner_timer.setInterval(INTERVAL_SECONDS * 1000)
    _scanner_timer.timeout.connect(lambda: scan_once())
    _scanner_timer.start()

    # Nightly learning maintenance: ingest + stats + train + evidence
    # save when the app closes, so the evidence table is always
    # current regardless of which session collected the trades.
    from app.services.nightly_learning import run_nightly_learning

    app.aboutToQuit.connect(
        lambda: run_nightly_learning()
    )

    sys.exit(app.exec())
