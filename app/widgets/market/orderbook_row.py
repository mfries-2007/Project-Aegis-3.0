"""
Professional Order Book Row
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QHBoxLayout,
)


class OrderBookRow(QWidget):

    def __init__(self, side):

        super().__init__()

        self.side = side

        self.price = QLabel()

        self.size = QLabel()

        self.total = QLabel()

        layout = QHBoxLayout(self)

        layout.setContentsMargins(6, 2, 6, 2)

        layout.setSpacing(8)

        layout.addWidget(self.price, 3)

        layout.addWidget(self.size, 2)

        layout.addWidget(self.total, 2)

        self.price.setAlignment(Qt.AlignLeft)
        self.size.setAlignment(Qt.AlignRight)
        self.total.setAlignment(Qt.AlignRight)

        font = self.price.font()

        font.setPointSize(10)

        self.price.setFont(font)
        self.size.setFont(font)
        self.total.setFont(font)

        if side == "buy":

            self.price.setStyleSheet(
                "color:#00d26a;font-weight:bold;"
            )

        else:

            self.price.setStyleSheet(
                "color:#ff5555;font-weight:bold;"
            )

    def set_data(
        self,
        price,
        size,
        total,
    ):

        self.price.setText(f"{price:,.1f}")

        self.size.setText(f"{size:.4f}")

        self.total.setText(f"{total:.4f}")