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

from app.services.symbol_service import symbol_service
from app.services.trade_mode_service import trade_mode_service


class TerminalToolbar(QWidget):

    def __init__(self):
        super().__init__()

        self.symbol_service = symbol_service
        self.trade_mode_service = trade_mode_service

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

        # ---------------------------------
        # SYMBOL
        # ---------------------------------

        self.symbol = QComboBox()
        self.symbol.addItems(self.symbol_service.available())
        self.symbol.setCurrentText(self.symbol_service.current())
        self.symbol.currentTextChanged.connect(self.change_symbol)
        layout.addWidget(self.symbol)

        # ---------------------------------
        # TRADE MODE
        # ---------------------------------

        self.trade_mode = QComboBox()
        self.trade_mode.addItems(self.trade_mode_service.available())
        self.trade_mode.setCurrentText(self.trade_mode_service.current())
        self.trade_mode.currentTextChanged.connect(self.change_trade_mode)
        self.trade_mode.setToolTip(
            "SCALP: short-duration setups | SWING: stricter institutional setups"
        )
        layout.addWidget(self.trade_mode)

        # ---------------------------------
        # TIMEFRAME
        # ---------------------------------

        self.timeframe = QComboBox()
        self.timeframe.addItems([
            "1m",
            "5m",
            "15m",
            "1h",
            "4h",
        ])
        layout.addWidget(self.timeframe)

        # ---------------------------------
        # PRICE
        # ---------------------------------

        self.price = QLabel("$0")
        self.price.setStyleSheet("""
        color:white;
        font-size:15px;
        font-weight:bold;
        """)
        layout.addWidget(self.price)

        # ---------------------------------
        # DIRECTION
        # ---------------------------------

        self.direction = QLabel("WAIT")
        self.direction.setStyleSheet("""
        color:orange;
        font-weight:bold;
        """)
        layout.addWidget(self.direction)

        layout.addStretch()

        # ---------------------------------
        # STATUS
        # ---------------------------------

        self.status = QLabel("● Connected")
        self.status.setAlignment(Qt.AlignRight)
        self.status.setStyleSheet("""
        color:#00d26a;
        font-weight:bold;
        """)
        layout.addWidget(self.status)

    def change_symbol(self, symbol):
        self.symbol_service.set(symbol)

        print()
        print("=" * 60)
        print("ACTIVE SYMBOL:", symbol)
        print("=" * 60)
        print()

    def change_trade_mode(self, mode):
        self.trade_mode_service.set(mode)

        print()
        print("=" * 60)
        print("ACTIVE TRADE MODE:", mode)
        print("=" * 60)
        print()

    def update_toolbar(self, market):
        if self.symbol.currentText() != market.symbol:
            self.symbol.blockSignals(True)
            self.symbol.setCurrentText(market.symbol)
            self.symbol.blockSignals(False)

        self.trade_mode.blockSignals(True)
        self.trade_mode.setCurrentText(self.trade_mode_service.current())
        self.trade_mode.blockSignals(False)

        self.price.setText(f"${market.price:,.2f}")
        self.direction.setText(market.recommendation)
