from PySide6.QtCore import Qt

from PySide6.QtWidgets import (
    QLabel,
    QVBoxLayout,
    QWidget,
)


class JournalPage(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        label = QLabel("Journal")

        label.setAlignment(Qt.AlignCenter)

        layout.addWidget(label)
