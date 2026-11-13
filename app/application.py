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

    # Heartbeat FIRST, before MainWindow is built (2026-10-03). The
    # watchdog treats data/execution/app_heartbeat.json as older than 10
    # minutes as a dead app and relaunches it. install_stop_poller() only
    # runs near the end of run(), so until then the file still described
    # the PREVIOUS process. During a slow start the watchdog therefore saw
    # a stale heartbeat, launched another copy, and the copies piled up
    # (four observed at once) - which double-counted every trade.
    try:
        from app.services.autostart_service import write_heartbeat as _early_hb

        _early_hb()
    except Exception as error:  # noqa: BLE001 - never block startup
        print("[STARTUP] early heartbeat failed:", error)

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
        apply_boot_execution_mode,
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
    # Boot straight into AEGIS_BOOT_EXECUTION_MODE and arm that mode's
    # automation. Independent of autostart_requested(): an unattended
    # instance launched by the logon task has no human to click the
    # execution-mode dropdown, and an unarmed process accrues nothing
    # all day (the 2026-10-02 finding — rows by month had fallen
    # 35 -> 13 -> 2 while the machine sat idle between sessions).
    _boot_note = apply_boot_execution_mode()
    if _boot_note:
        print("[BOOT]", _boot_note)
    install_stop_poller(window)

    # UNATTENDED LIVE AUTOPILOT BOOT (operator executive order,
    # 2026-10-30). The toolbar toggle was deliberately in-process only
    # ("off again on restart"), which meant the watchdog's
    # heartbeat-stale relaunch silently paused real-money trading: it
    # happened on 2026-10-30 10:52Z and the live layer stayed down
    # until someone clicked the box again. AEGIS_LIVE_AUTOPILOT=1 (set
    # by uptime_start.bat and watchdog.ps1 next to the arm vars) asks
    # for it at boot; set_enabled() still runs every fail-closed check
    # itself -- LIVE_ALLOWED, AEGIS_EXEC_ENV=live, armed, kill switch
    # -- so the env can only ASK and the gates decide. The result is
    # written where an operator can prove what the process actually
    # did, without a console: the relaunch is windowless.
    import os as _os

    if _os.environ.get("AEGIS_LIVE_AUTOPILOT", "").strip() == "1":
        from app.services.live_autopilot_service import (
            live_autopilot_service,
        )

        note = live_autopilot_service.set_enabled(True)
        try:
            import json as _json
            from datetime import datetime as _dt, timezone as _tz

            from core.paths import DATA_DIR as _DATA_DIR

            state_path = (
                _DATA_DIR / "execution" / "live_autopilot_state.json"
            )
            state_path.write_text(
                _json.dumps(
                    {
                        "enabled": live_autopilot_service.is_enabled(),
                        "at": _dt.now(_tz.utc).isoformat(
                            timespec="seconds"
                        ),
                        "note": note,
                    },
                    indent=2,
                )
                + "\n",
                encoding="utf-8",
            )
        except Exception as error:  # noqa: BLE001 - boot must not die
            print("[BOOT] live autopilot state write failed:", error)

    # Always-on rotation scanner (docs/DATA_ACCRUAL_PLAN.md lever 2):
    # rotates symbol x trade_mode pairs through the real analysis
    # pipeline and the SAME automation tick the GUI path uses, so
    # accrual no longer depends on which symbol the GUI has selected.
    # The automation's own gates (cap, arming, kill switch) stay the
    # owners of what actually trades. Runs on the Qt main thread —
    # serialized with the GUI refresh, never overlapping it.
    from PySide6.QtCore import QMetaObject, QThread, Qt, QTimer

    from app.services.always_on_scanner import INTERVAL_SECONDS
    from app.workers.scanner_worker import ScannerWorker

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

    # The tick itself runs on a worker thread; the timer below only
    # enqueues. That keeps the GUI thread free for paint and input during
    # a slow scan, and — because autostart_service writes
    # data/execution/app_heartbeat.json from a main-thread timer — it also
    # keeps the watchdog heartbeat fresh, so a busy app is no longer
    # mistaken for a dead one. See app/workers/scanner_worker.py.
    _scanner_thread = QThread()
    _scanner_worker = ScannerWorker()
    _scanner_worker.moveToThread(_scanner_thread)
    _scanner_thread.start()

    _scanner_timer = QTimer(window)
    _scanner_timer.setInterval(INTERVAL_SECONDS * 1000)
    _scanner_timer.timeout.connect(
        lambda: QMetaObject.invokeMethod(
            _scanner_worker,
            "scan",
            Qt.QueuedConnection,
        )
    )
    _scanner_timer.start()

    # Keep both alive for the process lifetime: a QThread with no Python
    # reference can be garbage-collected and stop mid-tick.
    window._scanner_thread = _scanner_thread
    window._scanner_worker = _scanner_worker

    # REAL-MONEY trailing stop + trailing take-profit (operator order,
    # 2026-10-29: "wire them for real money then"). The live path places
    # ONE static bracket at entry and never returns to it, so without
    # this a real trade keeps the stop and target it opened with for its
    # whole life while the DEMO path trails tick-by-tick. Its own daemon
    # thread (not a QTimer): it must keep protecting an open position
    # even when the GUI is busy, and it only ever acts on trades
    # live_journal reports as open. ON by default; AEGIS_LIVE_TRAILING=0
    # opts out, AEGIS_LIVE_TRAILING_SECONDS sets the cadence.
    try:
        from app.services.live_trailing_service import live_trailing_service

        _trail_note = live_trailing_service.start()
        print(f"[LIVE TRAILING] {_trail_note}")
    except Exception as error:  # noqa: BLE001 - startup must not die
        # Failing to START the watcher must be loud: a static bracket on
        # a real position is exactly the gap this closes.
        print(f"[LIVE TRAILING] failed to start: {error}")

    # Nightly learning maintenance: ingest + stats + train + evidence
    # save when the app closes, so the evidence table is always
    # current regardless of which session collected the trades.
    from app.services.nightly_learning import run_nightly_learning

    def _shutdown():
        """Stop worker threads, THEN run the nightly chain.

        Order matters. run_nightly_learning() takes minutes. If it runs
        while the refresh or scanner thread is still alive, Qt destroys a
        running QThread during teardown and aborts the process: pythonw.exe,
        faulting module Qt6Core.dll, exception 0xc0000409, same offset
        every time. The Windows event log shows that crash daily, clustered
        at 22:00 when AEGIS_UptimeStop closes the app.

        aboutToQuit is the reliable hook for this: a widget closeEvent is
        not guaranteed to fire when the application quits, and this is the
        path the STOP_NOW poller uses.
        """
        # QUEUED WRITES (2026-11-13). Candle persists are fire-and-forget, so
        # whatever is still in the writer queue at this point is dropped when
        # the process dies -- silently, with no error anywhere. Drain first,
        # then stop the threads that produce more work.
        try:
            from storage.database.writer_queue import drain_writers

            if not drain_writers(15.0):
                print("[SHUTDOWN] writer queue did not drain in 15s")
        except Exception as error:  # noqa: BLE001 - shutdown must not raise
            print("[SHUTDOWN] writer drain failed:", error)

        try:
            _scanner_timer.stop()
            _scanner_worker.stop()
            _scanner_thread.quit()
            if not _scanner_thread.wait(5000):
                _scanner_thread.terminate()
                _scanner_thread.wait()
            _scanner_worker.deleteLater()
            _scanner_thread.deleteLater()
        except Exception as error:  # noqa: BLE001 - shutdown must not raise
            print("[SHUTDOWN] scanner stop failed:", error)

        try:
            terminal = window.centralWidget().widget()
            stop = getattr(terminal, "stop_workers", None)
            if callable(stop):
                stop()
        except Exception as error:  # noqa: BLE001 - shutdown must not raise
            print("[SHUTDOWN] terminal stop failed:", error)

        try:
            run_nightly_learning()
        except Exception as error:  # noqa: BLE001 - app exit must not raise
            print("[SHUTDOWN] nightly learning failed:", error)

        # The learning chain writes trades and evidence too; drain again so the
        # last of it lands before the interpreter goes away.
        try:
            from storage.database.writer_queue import shutdown_writers

            shutdown_writers(15.0)
        except Exception as error:  # noqa: BLE001 - app exit must not raise
            print("[SHUTDOWN] writer shutdown failed:", error)

    app.aboutToQuit.connect(_shutdown)

    sys.exit(app.exec())
