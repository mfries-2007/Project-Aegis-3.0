"""
Professional Order Book Price Separator
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QFrame


class PriceSeparator(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.setContentsMargins(0, 8, 0, 8)

        top = QFrame()
        top.setFrameShape(QFrame.HLine)

        bottom = QFrame()
        bottom.setFrameShape(QFrame.HLine)

        title = QLabel("MARK PRICE")
        title.setAlignment(Qt.AlignCenter)

        self.price = QLabel("--")
        self.price.setAlignment(Qt.AlignCenter)

        self.spread = QLabel("Spread --")
        self.spread.setAlignment(Qt.AlignCenter)

        font = self.price.font()
        font.setPointSize(13)
        font.setBold(True)
        self.price.setFont(font)

        layout.addWidget(top)
        layout.addWidget(title)
        layout.addWidget(self.price)
        layout.addWidget(self.spread)
        layout.addWidget(bottom)

    def set_price(
        self,
        price,
        spread,
    ):

        self.price.setText(f"{price:.1f}")

        self.spread.setText(
            f"Spread {spread:.2f}"
        )
