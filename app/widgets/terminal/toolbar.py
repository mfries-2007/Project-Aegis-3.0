"""
Professional Trading Toolbar.

Layout contract (2026-09 consolidation, approved):

- The bar carries only per-second controls: SYMBOL, the analysis mode
  (ANALYSIS | PAPER | DEMO), the SCALP/SWING mode, price, direction,
  and the execution-state buttons (ARM / DEMO / KILL SWITCH). This
  keeps the bar on one line at any sane window width so the app never
  needs to scroll side to side.
- Everything else — connection status, paper-trade actions, paper
  automation, chart timeframe, funding goal, Excel export, color
  theme — lives under the "..." overflow menu (same pattern as a
  browser's three-dot menu).
- Every color comes from ui.theme tokens; no hex literals here. The
  theme submenu re-applies the stylesheet live and the semantic hues
  (win/loss/armed/kill) keep their meaning in every theme.
"""

from PySide6.QtCore import Signal
from PySide6.QtGui import QAction, QActionGroup, QKeySequence, QShortcut

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QHBoxLayout,
    QComboBox,
    QPushButton,
    QInputDialog,
    QMenu,
    QToolButton,
)

from app.services.demo_trading_service import demo_trading_service
from app.services.live_autopilot_service import live_autopilot_service
from app.services.execution_safety_service import execution_safety_service
from app.services.symbol_service import symbol_service
from app.services.trade_mode_service import (
    execution_mode_service,
    trade_mode_service,
)
from app.services.paper_trading_service import paper_trading_service
from app.services.funding_goal_service import funding_goal_service
from app.services.active_wallet_service import active_wallet_service
from ui import theme as ui_theme


class TerminalToolbar(QWidget):

    paper_entry_requested = Signal()
    live_order_requested = Signal()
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
        # Exposed for the latency status panel. The demo service is the
        # sanctioned owner of execution-layer reads; the widget layer
        # must not import execution.* directly.
        self.demo_trading_service = demo_trading_service
        self.execution_safety_service = execution_safety_service
        self.funding_goal_service = funding_goal_service
        self.active_wallet_service = active_wallet_service

        # Paper-control state (drives the overflow-menu paper actions).
        self._paper_enabled = False
        self._paper_has_position = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(6)
        # Referenced by _build_overflow_menu: the ⋮ button joins
        # the bar after the stretch (right-aligned).
        self._bar_layout = layout

        title = QLabel("AEGIS")
        title.setStyleSheet(
            "font-size:18px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("accent")
        )
        layout.addWidget(title)

        # ---------------------------------
        # SYMBOL  (stays on the bar)
        # ---------------------------------

        self.symbol = QComboBox()
        self.symbol.addItems(self.symbol_service.available())
        self.symbol.setCurrentText(self.symbol_service.current())
        self.symbol.currentTextChanged.connect(self.change_symbol)
        layout.addWidget(self.symbol)

        # ---------------------------------
        # SCALP / SWING  (stays on the bar)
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
        # ANALYSIS | PAPER | DEMO  (stays on the bar)
        # ---------------------------------

        self.execution_mode = QComboBox()
        self.execution_mode.addItems(self.execution_mode_service.available())
        self.execution_mode.setCurrentText(self.execution_mode_service.current())
        self.execution_mode.currentTextChanged.connect(self.change_execution_mode)
        self.execution_mode.setToolTip(
            "ANALYSIS: recommendations only | PAPER: manage virtual trades "
            "| DEMO: real Delta demo-account trading (requires ARM)"
        )
        layout.addWidget(self.execution_mode)

        # ---------------------------------
        # EXECUTION STATE  (stays on the bar)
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

        # ---------------------------------
        # PRICE + DIRECTION  (live readouts)
        # ---------------------------------

        self.price = QLabel("$0")
        self.price.setStyleSheet(
            "color:%s;font-size:15px;font-weight:bold;"
            "font-family:%s;"
            % (
                ui_theme.theme().color("text"),
                ui_theme.NUMERIC_FONT_FAMILY,
            )
        )
        layout.addWidget(self.price)

        self.direction = QLabel("WAIT")
        self.direction.setStyleSheet(
            "color:%s;font-weight:bold;"
            % ui_theme.theme().color("warn")
        )
        layout.addWidget(self.direction)

        layout.addStretch()

        # ---------------------------------
        # STATUS  — moved under the ⋮ menu (2026-09 spec):
        # the bar carries only per-second controls.
        # ---------------------------------

        self._build_overflow_menu()

        # Now that all widgets exist, reflect current safety state
        self.refresh_safety_indicators()

    # -------------------------------------------------
    # Overflow menu
    # -------------------------------------------------

    def _build_overflow_menu(self):
        self.menu_button = QToolButton()
        self.menu_button.setText("⋮")
        self.menu_button.setToolTip(
            "Everything except the per-second controls: paper-trade "
            "actions, paper automation, chart timeframe, funding goal, "
            "Excel export and the color theme."
        )
        self.menu_button.setStyleSheet(
            "QToolButton{background:%s;border:1px solid %s;"
            "border-radius:6px;padding:6px 12px;color:%s;font-weight:bold;}"
            "QToolButton:hover{border:1px solid %s;}"
            % (
                ui_theme.theme().color("raised"),
                ui_theme.theme().color("border"),
                ui_theme.theme().color("text"),
                ui_theme.theme().color("accent"),
            )
        )

        menu = QMenu(self.menu_button)
        menu.aboutToShow.connect(self._sync_menu)

        # -- Connection status (read-only first item) ----

        self.action_connection = QAction(
            "Connection: ● Connected", menu
        )
        self.action_connection.setEnabled(False)
        menu.addAction(self.action_connection)

        menu.addSeparator()

        # -- Paper trade actions -------------------------

        paper_menu = menu.addMenu("Paper trade")
        self.action_paper_entry = QAction("Entry", paper_menu)
        self.action_paper_entry.triggered.connect(
            self.paper_entry_requested.emit
        )
        paper_menu.addAction(self.action_paper_entry)

        self.action_paper_close = QAction("Close position", paper_menu)
        self.action_paper_close.triggered.connect(
            self.paper_close_requested.emit
        )
        paper_menu.addAction(self.action_paper_close)

        self.action_paper_partial = QAction("Partial 50% exit", paper_menu)
        self.action_paper_partial.triggered.connect(
            self.paper_partial_requested.emit
        )
        paper_menu.addAction(self.action_paper_partial)

        self.action_paper_breakeven = QAction("Move stop to break-even", paper_menu)
        self.action_paper_breakeven.triggered.connect(
            self.paper_breakeven_requested.emit
        )
        paper_menu.addAction(self.action_paper_breakeven)

        # -- Paper automation ----------------------------

        self.action_auto = QAction("Paper automation: OFF", menu)
        self.action_auto.triggered.connect(self.toggle_automation)
        menu.addAction(self.action_auto)

        menu.addSeparator()

        # -- Chart timeframe -----------------------------

        timeframe_menu = menu.addMenu("Chart timeframe")
        timeframe_group = QActionGroup(timeframe_menu)
        timeframe_group.setExclusive(True)
        self.timeframe = "1m"  # no live consumer yet; menu keeps parity
        for option in ("1m", "5m", "15m", "1h", "4h"):
            action = QAction(option, timeframe_menu)
            action.setCheckable(True)
            action.setChecked(option == self.timeframe)
            action.triggered.connect(
                lambda _checked=False, value=option: self.change_timeframe(value)
            )
            timeframe_group.addAction(action)
            timeframe_menu.addAction(action)

        menu.addSeparator()

        # -- Theme ---------------------------------------

        theme_menu = menu.addMenu("Theme")
        theme_group = QActionGroup(theme_menu)
        theme_group.setExclusive(True)
        self._theme_actions = {}
        for key, tokens in ui_theme.THEMES.items():
            action = QAction(tokens["display_name"], theme_menu)
            action.setCheckable(True)
            action.setChecked(key == ui_theme.theme().name)
            action.triggered.connect(
                lambda _checked=False, name=key: self.select_theme(name)
            )
            theme_group.addAction(action)
            theme_menu.addAction(action)
            self._theme_actions[key] = action

        menu.addSeparator()

        # -- Tools ---------------------------------------

        self.action_live_order = QAction("Review one live order...", menu)
        self.action_live_order.setToolTip(
            "Review and explicitly confirm one real-money order; ANALYSIS mode only."
        )
        self.action_live_order.triggered.connect(
            self.live_order_requested.emit
        )
        menu.addAction(self.action_live_order)

        # Unattended real-money autopilot (operator amendment 5b,
        # 2026-10-29). OFF in every fresh session by design - there is
        # deliberately no file that restores it - so this action is how
        # the operator turns it on after arming, and how they see that
        # it is on.
        self.action_live_autopilot = QAction(
            "LIVE AUTOPILOT (real money)…", menu
        )
        self.action_live_autopilot.setCheckable(True)
        self.action_live_autopilot.setChecked(
            live_autopilot_service.is_enabled()
        )
        self.action_live_autopilot.setToolTip(
            "Place real-money orders unattended on the approved live "
            "cells. Requires ARM + AEGIS_EXEC_ENV=live; off again on "
            "restart. Stops itself after 3 consecutive losses or a 5% "
            "daily loss."
        )
        self.action_live_autopilot.triggered.connect(
            self.toggle_live_autopilot
        )
        menu.addAction(self.action_live_autopilot)

        self.action_funding = QAction("Funding goal…", menu)
        self.action_funding.triggered.connect(self.configure_funding_goal)
        menu.addAction(self.action_funding)

        self.action_wallet = QAction("Trading allocation...", menu)
        self.action_wallet.triggered.connect(self.configure_active_wallet)
        menu.addAction(self.action_wallet)

        self.action_export = QAction("Export trades to Excel…", menu)
        self.action_export.triggered.connect(self.export_xlsx_requested.emit)
        menu.addAction(self.action_export)

        self.menu_button.setMenu(menu)
        self.menu_button.setPopupMode(QToolButton.InstantPopup)
        self._bar_layout.addWidget(self.menu_button)

    def _sync_menu(self):
        """Reflect execution mode + position state on the menu actions."""
        in_paper = self.execution_mode.currentText() == "PAPER"
        self.action_live_order.setEnabled(
            self.execution_mode.currentText() == "ANALYSIS"
        )
        self.action_live_autopilot.setEnabled(
            self.execution_mode.currentText() == "ANALYSIS"
        )
        self.action_live_autopilot.setChecked(
            live_autopilot_service.is_enabled()
        )
        self.action_paper_entry.setVisible(in_paper)
        self.action_paper_close.setVisible(in_paper)
        self.action_paper_partial.setVisible(in_paper)
        self.action_paper_breakeven.setVisible(in_paper)
        self.action_paper_entry.setEnabled(
            in_paper and self._paper_enabled and not self._paper_has_position
        )
        self.action_paper_close.setEnabled(
            in_paper and self._paper_enabled and self._paper_has_position
        )
        self.action_paper_partial.setEnabled(
            in_paper and self._paper_enabled and self._paper_has_position
        )
        self.action_paper_breakeven.setEnabled(
            in_paper and self._paper_enabled and self._paper_has_position
        )
        automation = self.paper_trading_service.automation_enabled()
        self.action_auto.setText(
            "Paper automation: ON" if automation else "Paper automation: OFF"
        )

    # -------------------------------------------------
    # Handlers
    # -------------------------------------------------

    def change_symbol(self, symbol):
        self.symbol_service.set(symbol)

        print()
        print("=" * 60)
        print("ACTIVE SYMBOL:", symbol)
        print("=" * 60)
        print()

    def change_timeframe(self, timeframe):
        self.timeframe = timeframe
        print("[TIMEFRAME]", timeframe)

    def select_theme(self, name):
        from PySide6.QtWidgets import QApplication

        from ui.theme import apply_theme

        display = apply_theme(QApplication.instance(), name)
        print("[THEME]", display)
        self.refresh_safety_indicators()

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

    def configure_active_wallet(self):
        """Set the ABSOLUTE amount the autopilot may trade with.

        Deliberately an amount, not a fraction: the operator decides the
        dollar figure and the autopilot cannot exceed it. The rail is
        enforced in app/services/analysis_service.py::analyze() (the
        executor seam both always_on_scanner and terminal_state_service
        reach), so the amount set here is what the engine sizes against,
        everywhere -- including every GUI refresh that reaches the same
        method.
        """
        current = self.active_wallet_service.config() or {}
        amount, accepted = QInputDialog.getDouble(
            self,
            "Trading allocation",
            "Amount the autopilot may trade with ($):",
            float(current.get("amount") or 0.0),
            0.01,
            1_000_000_000.0,
            2,
        )
        if not accepted:
            return
        label, accepted = QInputDialog.getText(
            self,
            "Trading allocation",
            "Label:",
            text=current.get("label") or "APPROVED TO TRADE",
        )
        if accepted:
            self.active_wallet_service.set_allocation(
                amount=amount, label=label
            )

    def toggle_automation(self):
        enabled = not self.paper_trading_service.automation_enabled()
        self.paper_trading_service.set_automation(enabled)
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
        # The live autopilot is tied to ANALYSIS, the same mode the
        # manual review dialog needs: leaving it must stop real-money
        # automation, not leave it running behind a mode switch.
        if mode != "ANALYSIS" and live_autopilot_service.is_enabled():
            live_autopilot_service.set_enabled(False)
        print()
        print("=" * 60)
        print("EXECUTION MODE:", mode)
        print("=" * 60)
        print()

    def toggle_demo(self):
        if demo_trading_service.is_enabled():
            note = demo_trading_service.set_enabled(False)
        else:
            note = demo_trading_service.set_enabled(True)
        self.refresh_safety_indicators()

    def toggle_live_autopilot(self):
        """Arm or drop unattended real-money orders.

        The check state is set by the action BEFORE this runs, so it is
        read back off the service rather than trusted - a refused enable
        must leave the box unticked, not showing a lie.
        """
        if live_autopilot_service.is_enabled():
            live_autopilot_service.set_enabled(False)
        else:
            live_autopilot_service.set_enabled(True)
        self.action_live_autopilot.setChecked(
            live_autopilot_service.is_enabled()
        )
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

    # -------------------------------------------------
    # State refresh
    # -------------------------------------------------

    def refresh_safety_indicators(self):
        """Reflect kill-switch / arm state on the toolbar labels.
        Colors come from theme tokens — semantic hues are stable."""
        engaged = execution_safety_service.is_engaged()
        self.kill_switch.setText("KILLED" if engaged else "KILL SWITCH")
        self.kill_switch.setStyleSheet(
            "color:%s;font-weight:bold;"
            % ui_theme.theme().color("kill")
            if engaged
            else ""
        )
        armed = execution_safety_service.is_armed()
        self.arm_button.setText("ARM: ON" if armed else "ARM: OFF")
        self.arm_button.setStyleSheet(
            "color:%s;font-weight:bold;"
            % ui_theme.theme().color("armed")
            if armed
            else ""
        )
        demo_on = demo_trading_service.is_enabled()
        self.demo_toggle.setText("DEMO: ON" if demo_on else "DEMO: OFF")
        self.demo_toggle.setStyleSheet(
            "color:%s;font-weight:bold;"
            % ui_theme.theme().color("demo_on")
            if demo_on
            else ""
        )
        self.action_connection.setText(
            "Connection: ● KILL SWITCH"
            if engaged
            else "Connection: ● Connected"
        )
        for key, action in self._theme_actions.items():
            action.setChecked(key == ui_theme.theme().name)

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

    def set_paper_controls(self, enabled, has_position=False, wallet_stale=None):
        """Show/hide the paper controls in the toolbar.

        When the approved-trading amount is stale (balance moved, mode
        changed, or a loss threshold was crossed since last re-confirmation)
        the paper-position controls are hidden until the operator re-confirms
        the amount. A stale cap that looks live is the worst of both worlds.
        """
        # 2026-10-10 regression fix: this method used to call
        # `self.paper_toggle_menu.setVisible(...)`,
        # `self.paper_controls_frame.setVisible(...)` and
        # `self._update_paper_controls_text()` -- three names that exist
        # nowhere in the toolbar. The AttributeError escaped
        # Terminal.update_terminal() at the set_paper_controls() call,
        # which sits BEFORE update_portfolio() in the refresh, so the
        # exception aborted every panel update after it: the whole GUI
        # sat on its initial "--" forever while only the toolbar BTC
        # price (written earlier in the same pass) ever changed.
        #
        # The paper controls live in the overflow menu, so the only
        # gate that exists is the same _paper_enabled/_paper_has_position
        # state _sync_menu() reads. A stale approved-trading amount
        # disables the lot until the operator re-confirms: a stale cap
        # that looks live is the worst of both worlds.
        self._paper_enabled = bool(enabled) and not wallet_stale
        self._paper_has_position = bool(has_position)
