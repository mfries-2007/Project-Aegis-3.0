from PySide6.QtCore import Qt
from PySide6.QtGui import QFont

from PySide6.QtWidgets import QLabel

from app.widgets.card import Card


class MetricCard(Card):

    def __init__(
        self,
        title,
        value,
    ):

        super().__init__()

        title_label = QLabel(title)

        value_label = QLabel(value)

        title_label.setAlignment(Qt.AlignLeft)

        value_label.setAlignment(Qt.AlignCenter)

        value_label.setFont(
            QFont(
                "Segoe UI",
                20,
                QFont.Bold,
            )
        )

        self.value = value_label

        self.layout.addWidget(title_label)

        self.layout.addStretch()

        self.layout.addWidget(value_label)

        self.layout.addStretch()

    def setValue(self, value):

        self.value.setText(str(value))
