"""
Professional Trading Toolbar
"""

from PySide6.QtCore import Qt, Signal

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QHBoxLayout,
    QComboBox,
    QPushButton,
    QInputDialog,
)

from app.services.symbol_service import symbol_service
from app.services.trade_mode_service import (
    execution_mode_service,
    trade_mode_service,
)
from app.services.paper_trading_service import paper_trading_service
from app.services.funding_goal_service import funding_goal_service


class TerminalToolbar(QWidget):

    paper_entry_requested = Signal()
    paper_close_requested = Signal()
    paper_partial_requested = Signal()
    paper_breakeven_requested = Signal()

    def __init__(self):
        super().__init__()

        self.symbol_service = symbol_service
        self.trade_mode_service = trade_mode_service
        self.execution_mode_service = execution_mode_service
        self.paper_trading_service = paper_trading_service
        self.funding_goal_service = funding_goal_service

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)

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

        self.execution_mode = QComboBox()
        self.execution_mode.addItems(self.execution_mode_service.available())
        self.execution_mode.setCurrentText(self.execution_mode_service.current())
        self.execution_mode.currentTextChanged.connect(self.change_execution_mode)
        self.execution_mode.setToolTip(
            "ANALYSIS: recommendations only | PAPER: manage virtual trades"
        )
        layout.addWidget(self.execution_mode)

        self.paper_entry = QPushButton("PAPER ENTRY")
        self.paper_entry.clicked.connect(self.paper_entry_requested.emit)
        self.paper_entry.setEnabled(False)
        layout.addWidget(self.paper_entry)

        self.paper_close = QPushButton("CLOSE PAPER")
        self.paper_close.clicked.connect(self.paper_close_requested.emit)
        self.paper_close.setEnabled(False)
        layout.addWidget(self.paper_close)

        self.paper_partial = QPushButton("PARTIAL 50%")
        self.paper_partial.clicked.connect(self.paper_partial_requested.emit)
        self.paper_partial.setEnabled(False)
        layout.addWidget(self.paper_partial)

        self.paper_breakeven = QPushButton("BREAK EVEN")
        self.paper_breakeven.clicked.connect(self.paper_breakeven_requested.emit)
        self.paper_breakeven.setEnabled(False)
        layout.addWidget(self.paper_breakeven)

        self.funding_goal = QPushButton("FUNDING GOAL")
        self.funding_goal.clicked.connect(self.configure_funding_goal)
        layout.addWidget(self.funding_goal)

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

    def configure_funding_goal(self):
        target, accepted = QInputDialog.getDouble(
            self, "Funding goal", "Target amount ($):", 0, 0.01, 1000000000, 2
        )
        if not accepted:
            return
        label, accepted = QInputDialog.getText(
            self, "Funding goal", "Label:", text="Funding goal"
        )
        if accepted:
            self.funding_goal_service.set_goal(target, label)

    def change_trade_mode(self, mode):
        self.trade_mode_service.set(mode)

        print()
        print("=" * 60)
        print("ACTIVE TRADE MODE:", mode)
        print("=" * 60)
        print()

    def change_execution_mode(self, mode):
        self.execution_mode_service.set(mode)
        self.paper_trading_service.set_enabled(mode == "PAPER")
        print()
        print("=" * 60)
        print("EXECUTION MODE:", mode)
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
        self.execution_mode.blockSignals(True)
        self.execution_mode.setCurrentText(self.execution_mode_service.current())
        self.execution_mode.blockSignals(False)

        self.price.setText(f"${market.price:,.2f}")
        self.direction.setText(market.recommendation)

    def set_paper_controls(self, enabled, has_position=False):
        for widget in (
            self.paper_entry,
            self.paper_close,
            self.paper_partial,
            self.paper_breakeven,
        ):
            widget.setVisible(enabled)
        self.paper_entry.setEnabled(enabled and not has_position)
        self.paper_close.setEnabled(enabled and has_position)
        self.paper_partial.setEnabled(enabled and has_position)
        self.paper_breakeven.setEnabled(enabled and has_position)
