from PySide6.QtCore import Qt

from PySide6.QtWidgets import (
    QMainWindow,
    QScrollArea,
)

from app.widgets.terminal.terminal import Terminal


class MainWindow(QMainWindow):

    def __init__(self):

        super().__init__()

        self.setWindowTitle("AEGIS")

        self.resize(1600, 900)

        terminal = Terminal()

        scroll = QScrollArea()

        scroll.setWidgetResizable(True)

        scroll.setHorizontalScrollBarPolicy(
            Qt.ScrollBarAlwaysOff
        )

        scroll.setVerticalScrollBarPolicy(
            Qt.ScrollBarAsNeeded
        )

        scroll.setWidget(
            terminal
        )

        self.setCentralWidget(
            scroll
        )

    def closeEvent(self, event):
        """Stop worker threads before the window is destroyed.

        Qt aborts (0xc0000409 in Qt6Core.dll) if a running QThread is
        destroyed. The MainWindow is the top-level widget, so its close
        event is the last reliable point to join the refresh thread.
        """
        terminal = self.centralWidget().widget()
        stop = getattr(terminal, "stop_workers", None)
        if callable(stop):
            try:
                stop()
            except Exception as error:  # noqa: BLE001 - close must not raise
                print("[SHUTDOWN] terminal stop_workers failed:", error)
        super().closeEvent(event)
