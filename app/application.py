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

    # Nightly learning maintenance: ingest + stats + train + evidence
    # save when the app closes, so the evidence table is always
    # current regardless of which session collected the trades.
    from app.services.nightly_learning import run_nightly_learning

    app.aboutToQuit.connect(
        lambda: run_nightly_learning()
    )

    sys.exit(app.exec())
