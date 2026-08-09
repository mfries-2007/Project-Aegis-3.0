import sys

from PySide6.QtWidgets import QApplication

from app.windows.main_window import MainWindow
from pathlib import Path

def run():
    """Create and run the desktop application."""
    app = QApplication.instance() or QApplication(sys.argv)

    style_path = Path(__file__).parent / "themes" / "dark.qss"

    app.setStyleSheet(style_path.read_text(encoding="utf-8"))
    window = MainWindow()

    window.showMaximized()

    sys.exit(app.exec())
