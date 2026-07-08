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

        title = QLabel("AEGIS")

        title.setStyleSheet("""
        font-size:18px;
        font-weight:bold;
        color:#4da3ff;
        """)

        layout.addWidget(title)

        self.symbol = QComboBox()

        self.symbol.addItems([
            "BTCUSDT",
            "ETHUSDT",
        ])

        layout.addWidget(self.symbol)

        self.timeframe = QComboBox()

        self.timeframe.addItems([
            "1m",
            "5m",
            "15m",
            "1h",
            "4h",
        ])

        layout.addWidget(self.timeframe)

        layout.addStretch()

        status = QLabel("● Connected")

        status.setAlignment(Qt.AlignRight)

        status.setStyleSheet("""
        color:#00d26a;
        font-weight:bold;
        """)

        layout.addWidget(status)