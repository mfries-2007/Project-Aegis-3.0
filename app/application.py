import sys

from PySide6.QtWidgets import QApplication

from app.windows.main_window import MainWindow
from pathlib import Path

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
    style_path = Path(__file__).parent / "themes" / "dark.qss"

    app.setStyleSheet(style_path.read_text(encoding="utf-8"))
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
