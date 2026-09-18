"""
Professional Trading Toolbar
"""

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QKeySequence, QShortcut

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QHBoxLayout,
    QComboBox,
    QPushButton,
    QInputDialog,
)

from app.services.demo_trading_service import demo_trading_service
from app.services.execution_safety_service import execution_safety_service
from app.services.symbol_service import symbol_service
from app.services.trade_mode_service import (
    execution_mode_service,
    trade_mode_service,
)
from app.services.paper_trading_service import paper_trading_service
from app.services.funding_goal_service import funding_goal_service
from config.instruments import quantity_for_lots


class TerminalToolbar(QWidget):

    paper_entry_requested = Signal()
    paper_close_requested = Signal()
    paper_partial_requested = Signal()
    paper_breakeven_requested = Signal()
    export_xlsx_requested = Signal()
    kill_switch_engaged = Signal(str)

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
            "ANALYSIS: recommendations only | PAPER: manage virtual trades "
            "| DEMO: real Delta demo-account trading (requires ARM)"
        )
        layout.addWidget(self.execution_mode)

        self.paper_entry = QPushButton("PAPER ENTRY")
        self.paper_entry.clicked.connect(self.paper_entry_requested.emit)
        self.paper_entry.setEnabled(False)
        self.paper_entry.setVisible(False)
        layout.addWidget(self.paper_entry)

        self.paper_close = QPushButton("CLOSE PAPER")
        self.paper_close.clicked.connect(self.paper_close_requested.emit)
        self.paper_close.setEnabled(False)
        self.paper_close.setVisible(False)
        layout.addWidget(self.paper_close)

        self.paper_partial = QPushButton("PARTIAL 50%")
        self.paper_partial.clicked.connect(self.paper_partial_requested.emit)
        self.paper_partial.setEnabled(False)
        self.paper_partial.setVisible(False)
        layout.addWidget(self.paper_partial)

        self.paper_breakeven = QPushButton("BREAK EVEN")
        self.paper_breakeven.clicked.connect(self.paper_breakeven_requested.emit)
        self.paper_breakeven.setEnabled(False)
        self.paper_breakeven.setVisible(False)
        layout.addWidget(self.paper_breakeven)

        self.auto_toggle = QPushButton("AUTO: OFF")
        self.auto_toggle.clicked.connect(self.toggle_automation)
        self.auto_toggle.setToolTip(
            "Automated PAPER_SYSTEM trading: auto-enter execution-ready "
            "decisions and manage SL/TP, break-even, trailing and partial "
            "exits. Paper account only — never a live order."
        )
        layout.addWidget(self.auto_toggle)

        self.funding_goal = QPushButton("FUNDING GOAL")
        self.funding_goal.clicked.connect(self.configure_funding_goal)
        layout.addWidget(self.funding_goal)

        self.export_xlsx = QPushButton("EXPORT XLSX")
        self.export_xlsx.clicked.connect(self.export_xlsx_requested.emit)
        self.export_xlsx.setToolTip(
            "Export all closed trades (signal + paper) to an Excel sheet with total PnL"
        )
        layout.addWidget(self.export_xlsx)

        # ---------------------------------
        # KILL SWITCH (execution layer hard stop)
        # ---------------------------------

        self.kill_switch = QPushButton("KILL SWITCH")
        self.kill_switch.setToolTip(
            "Hard stop (Ctrl+Alt+K): writes data/execution/KILL_SWITCH so "
            "every order attempt is refused, and cancels all resting "
            "orders if the execution layer is armed. Affects only the "
            "execution layer — paper trading keeps running."
        )
        self.kill_switch.clicked.connect(self.engage_kill_switch)
        layout.addWidget(self.kill_switch)
        shortcut = QShortcut(QKeySequence("Ctrl+Alt+K"), self)
        shortcut.activated.connect(self.engage_kill_switch)

        self.arm_button = QPushButton("ARM: OFF")
        self.arm_button.setToolTip(
            "Arm the execution layer in-process. Requires you to set "
            "AEGIS_EXEC_ARMED=1 in the environment first — the app never "
            "arms itself, and the kill switch overrides this button."
        )
        self.arm_button.clicked.connect(self.toggle_arm)
        layout.addWidget(self.arm_button)

        self.demo_toggle = QPushButton("DEMO: OFF")
        self.demo_toggle.setToolTip(
            "Demo-account automation (testnet, virtual funds): routes "
            "execution-ready decisions into real demo orders via the "
            "risk gate. Requires ARM first; kill switch overrides."
        )
        self.demo_toggle.clicked.connect(self.toggle_demo)
        layout.addWidget(self.demo_toggle)
        self.refresh_safety_indicators()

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

    def refresh_safety_indicators(self):
        """Reflect kill-switch / arm state on the toolbar labels."""
        engaged = execution_safety_service.is_engaged()
        self.kill_switch.setText("KILLED" if engaged else "KILL SWITCH")
        self.kill_switch.setStyleSheet(
            "color:#ff4d4d;font-weight:bold;" if engaged else ""
        )
        armed = execution_safety_service.is_armed()
        self.arm_button.setText("ARM: ON" if armed else "ARM: OFF")
        self.arm_button.setStyleSheet(
            "color:#ffb84d;font-weight:bold;" if armed else ""
        )
        demo_on = demo_trading_service.is_enabled()
        self.demo_toggle.setText("DEMO: ON" if demo_on else "DEMO: OFF")
        self.demo_toggle.setStyleSheet(
            "color:#4da3ff;font-weight:bold;" if demo_on else ""
        )
        self.status.setText(
            "● KILL SWITCH" if engaged else "● Connected"
        )
        self.status.setStyleSheet(
            "color:#ff4d4d;font-weight:bold;"
            if engaged
            else "color:#00d26a;font-weight:bold;"
        )

    def toggle_demo(self):
        if demo_trading_service.is_enabled():
            note = demo_trading_service.set_enabled(False)
        else:
            note = demo_trading_service.set_enabled(True)
        self.refresh_safety_indicators()

    def toggle_arm(self):
        if execution_safety_service.is_armed():
            note = execution_safety_service.disarm("toolbar toggle")
            print(note)
        else:
            ok, note = execution_safety_service.try_arm("toolbar toggle")
            print(note)
            if not ok:
                print(
                    "To allow arming: set AEGIS_EXEC_ARMED=1 in the "
                    "environment, then press ARM again."
                )
        self.refresh_safety_indicators()

    def engage_kill_switch(self):
        from datetime import datetime

        note = execution_safety_service.engage_kill_switch(
            reason=f"toolbar {datetime.now():%H:%M}"
        )
        self.refresh_safety_indicators()
        self.kill_switch_engaged.emit(note)

    def toggle_automation(self):
        enabled = not self.paper_trading_service.automation_enabled()
        self.paper_trading_service.set_automation(enabled)
        self.auto_toggle.setText("AUTO: ON" if enabled else "AUTO: OFF")
        print()
        print("=" * 60)
        print("PAPER AUTOMATION:", "ENABLED" if enabled else "DISABLED")
        print("=" * 60)
        print()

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
        # DEMO mode drives real demo-account orders; still gated on the
        # ARM button + AEGIS_EXEC_ARMED by the demo service itself.
        if mode != "DEMO" and demo_trading_service.is_enabled():
            demo_trading_service.set_enabled(False)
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
        buttons = (
            self.paper_entry,
            self.paper_close,
            self.paper_partial,
            self.paper_breakeven,
        )
        for button in buttons:
            button.setVisible(enabled)
        self.paper_entry.setEnabled(enabled and not has_position)
        self.paper_close.setEnabled(enabled and has_position)
        self.paper_partial.setEnabled(enabled and has_position)
        self.paper_breakeven.setEnabled(enabled and has_position)
