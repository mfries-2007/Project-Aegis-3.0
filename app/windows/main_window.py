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