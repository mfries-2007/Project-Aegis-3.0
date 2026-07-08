from PySide6.QtWidgets import QMainWindow

from app.widgets.terminal.terminal import Terminal


class MainWindow(QMainWindow):

    def __init__(self):

        super().__init__()

        self.setWindowTitle("AEGIS")

        self.resize(1700, 950)

        self.setCentralWidget(
            Terminal()
        )