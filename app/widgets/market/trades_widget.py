from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QListWidget


class TradesWidget(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.addWidget(
            QLabel("Recent Trades")
        )

        self.list = QListWidget()

        layout.addWidget(
            self.list
        )
