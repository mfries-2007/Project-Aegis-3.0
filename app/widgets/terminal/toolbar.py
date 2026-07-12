"""
Professional Trading Toolbar
"""

from PySide6.QtCore import Qt

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QHBoxLayout,
    QComboBox,
)


class TerminalToolbar(QWidget):

    def __init__(self):

        super().__init__()

        layout = QHBoxLayout(self)

        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(12)

        # -------------------------
        # Title
        # -------------------------

        title = QLabel("AEGIS")

        title.setStyleSheet("""
        font-size:18px;
        font-weight:bold;
        color:#4da3ff;
        """)

        layout.addWidget(title)

        # -------------------------
        # Symbol
        # -------------------------

        self.symbol = QComboBox()

        self.symbol.addItems([
            "BTCUSD",
            "ETHUSD",
        ])

        layout.addWidget(self.symbol)

        # -------------------------
        # Timeframe
        # -------------------------

        self.timeframe = QComboBox()

        self.timeframe.addItems([
            "1m",
            "5m",
            "15m",
            "1h",
            "4h",
        ])

        layout.addWidget(self.timeframe)

        # -------------------------
        # Live Price
        # -------------------------

        self.price = QLabel("$0")

        self.price.setStyleSheet("""
        color:white;
        font-size:15px;
        font-weight:bold;
        """)

        layout.addWidget(self.price)

        # -------------------------
        # Market Direction
        # -------------------------

        self.direction = QLabel("WAIT")

        self.direction.setStyleSheet("""
        color:orange;
        font-weight:bold;
        """)

        layout.addWidget(self.direction)

        layout.addStretch()

        # -------------------------
        # Connection Status
        # -------------------------

        self.status = QLabel("● Connected")

        self.status.setAlignment(Qt.AlignRight)

        self.status.setStyleSheet("""
        color:#00d26a;
        font-weight:bold;
        """)

        layout.addWidget(self.status)

    
    def update_toolbar(self, market):

        self.symbol.setCurrentText(market.symbol)