"""
AEGIS Professional Trading Terminal
"""

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
)
from PySide6.QtCore import QThread, QTimer, Qt, QMetaObject

from app.layout.terminal_layout import TerminalLayout
from app.managers.module_manager import ModuleManager

from app.workers.terminal_worker import TerminalWorker


class Terminal(QWidget):

    def __init__(self):

        super().__init__()

        self.module = ModuleManager()

        self.layout_manager = TerminalLayout()
        self.layout_manager.build(self.module)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.layout_manager)
        self._latest_state = None
        self.module.toolbar.paper_entry_requested.connect(self.open_paper_trade)
        self.module.toolbar.export_xlsx_requested.connect(self.export_trades_workbook)
        self.module.toolbar.paper_close_requested.connect(self.close_paper_trade)
        self.module.toolbar.paper_partial_requested.connect(self.partial_paper_trade)
        self.module.toolbar.paper_breakeven_requested.connect(self.break_even_paper_trade)
        self.module.toolbar.kill_switch_engaged.connect(self.on_kill_switch_engaged)

        # ===========================
        # Worker
        # ===========================

        self.thread = QThread()

        self.worker = TerminalWorker()

        self.worker.moveToThread(self.thread)

        self.worker.updated.connect(self.update_terminal)

        self.worker.failed.connect(print)

        self.thread.start()

        self.timer = QTimer(self)

        self.timer.timeout.connect(
            lambda: QMetaObject.invokeMethod(
                self.worker,
                "refresh",
                Qt.QueuedConnection,
            )
        )

        self.timer.start(3000)

        QTimer.singleShot(
            0,
            lambda: QMetaObject.invokeMethod(
                self.worker,
                "refresh",
                Qt.QueuedConnection,
            ),
        )

    def update_terminal(self, state):
        self._latest_state = state

        # =======================
        # Toolbar
        # =======================

        self.module.toolbar.update_toolbar(
            state.market
        )
        has_paper_position = bool(state.paper_account and state.paper_account.open_positions)
        self.module.toolbar.set_paper_controls(
            state.execution_mode == "PAPER",
            has_paper_position,
        )

        # =======================
        # Left Column — money + tracking
        # =======================

        self.module.portfolio.update_portfolio(
            state.portfolio,
            state.funding_goal,
        )

        # Decay-carrying report: strategy_efficiency() is the per-cell
        # stats + Trend verdict feed this panel renders (the decay
        # monitor's FADING/WATCH/IMPROVED column lights from here).
        self.module.strategy_efficiency.update_report(
            state.strategy_efficiency
        )

        self.module.maker_trial.update_report(
            state.maker_trial
        )

        self.module.uptime.update_snapshot(
            state.uptime
        )

        # =======================
        # Right Column — trading + positions
        # =======================

        self.module.ai_decision.update_panel(
            state.ai
        )

        self.module.action.update_panel(
            state.ai
        )

        self.module.trade_explanation.update_explanation(
            state.ai
        )

        self.module.positions.update_positions(
            state.positions
        )

    def on_kill_switch_engaged(self, note):
        """Operator-facing confirmation of the hard stop."""
        print()
        print("=" * 60)
        print("KILL SWITCH ENGAGED — EXECUTION HARD STOP")
        print(note)
        print("=" * 60)
        print()
        try:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(self, "AEGIS Kill Switch", note)
        except Exception:  # noqa: BLE001 - headless contexts still get the print
            pass

    def open_paper_trade(self):
        if self._latest_state is None:
            return
        ai = self._latest_state.ai
        if self._latest_state.execution_mode != "PAPER":
            return
        candidate = {
            "execution_ready": ai.verdict.get("verdict") in {
                "EXECUTE", "HIGH CONVICTION", "GOOD"
            },
            "symbol": self._latest_state.market.symbol,
            "side": ai.side,
            "entry": ai.entry,
            "stop_loss": ai.stop_loss,
            "take_profit": ai.take_profit,
            "leverage": ai.leverage,
            "strategy": ai.strategy,
            "confidence": ai.confidence,
            "timeframe": "1m",
            "market_snapshot": {
                "symbol": self._latest_state.market.symbol,
                "price": self._latest_state.market.price,
                "recommendation": self._latest_state.market.recommendation,
            },
            "indicators": ai.analysis.get("indicators", {}),
            "candles": ai.analysis.get("candles", []),
            "regime": ai.analysis.get("market_state", ai.market_state),
            "risk": {
                "risk": ai.risk,
                "risk_score": ai.risk_score,
                "confidence": ai.confidence,
            },
            "source": "PAPER_MANUAL",
        }
        try:
            self.module.toolbar.paper_trading_service.open_candidate(
                candidate,
                max(float(ai.position_size), 0.00000001),
                session=self.module.toolbar.trade_mode_service.current(),
            )
        except (RuntimeError, ValueError) as error:
            print("[PAPER ENTRY]", error)

    def close_paper_trade(self):
        if self._latest_state is None:
            return
        symbol = self._latest_state.market.symbol
        price = self._latest_state.market.price
        try:
            self.module.toolbar.paper_trading_service.close_position(
                symbol, price, "MANUAL"
            )
        except (RuntimeError, ValueError) as error:
            print("[PAPER CLOSE]", error)

    def partial_paper_trade(self):
        if self._latest_state is None:
            return
        account = self._latest_state.paper_account
        if not account or not account.open_positions:
            return
        symbol = self._latest_state.market.symbol
        position = self.module.toolbar.paper_trading_service.engine.positions.get(symbol)
        if position is None:
            return
        quantity = position.remaining_quantity * 0.5
        try:
            self.module.toolbar.paper_trading_service.partial_exit(
                symbol, quantity, self._latest_state.market.price
            )
        except (RuntimeError, ValueError) as error:
            print("[PAPER PARTIAL]", error)

    def export_trades_workbook(self):
        """Export all closed trades to a timestamped Excel workbook."""
        try:
            from reports.excel_export import export_trades_workbook

            path = export_trades_workbook()
            print(f"[EXPORT] {path}")
        except (OSError, ValueError) as error:
            print("[EXPORT] failed:", error)

    def break_even_paper_trade(self):
        if self._latest_state is None:
            return
        try:
            self.module.toolbar.paper_trading_service.move_break_even(
                self._latest_state.market.symbol
            )
        except (RuntimeError, ValueError) as error:
            print("[PAPER BREAK EVEN]", error)

    def closeEvent(self, event):

        # Close-to-tray (operator request: keep the engine accruing paper
        # rows for the whole laptop session, GUI optional): the ✕ button
        # HIDES the window instead of quitting. The refresh timer keeps
        # firing, the always-on scanner keeps rotating symbols, paper
        # automation keeps trading. Real exit = tray icon menu -> Exit,
        # or the scheduled STOP_NOW file. Restore: click the tray icon.
        # Held behind AEGIS_CLOSE_QUITS=1 so the watchdog's stop semantics
        # can force a true quit if ever needed.
        import os as _os

        if not _os.environ.get("AEGIS_CLOSE_QUITS"):
            try:
                from PySide6.QtWidgets import QSystemTrayIcon, QMessageBox

                if (
                    QSystemTrayIcon.isSystemTrayAvailable()
                    and self._ensure_tray_icon()
                ):
                    event.ignore()
                    self.hide()
                    return
                QMessageBox.information(
                    self,
                    "AEGIS",
                    "System tray unavailable — closing will stop the "
                    "app. (Set AEGIS_CLOSE_QUITS=1 to skip this dialog.)",
                )
            except Exception as error:  # noqa: BLE001 - never trap the close
                print("[CLOSE-TO-TRAY] failed:", error)

        self.timer.stop()

        QMetaObject.invokeMethod(
            self.worker,
            "stop",
            Qt.QueuedConnection,
        )

        self.worker.stop()

        self.thread.quit()

        if not self.thread.wait(5000):

            self.thread.terminate()

            self.thread.wait()

        self.worker.deleteLater()

        self.thread.deleteLater()

        super().closeEvent(event)

    def _ensure_tray_icon(self):
        """Create the tray icon + menu once; True when the tray is live."""
        if getattr(self, "_tray", None) is not None:
            return True
        try:
            from PySide6.QtGui import QIcon

            from PySide6.QtWidgets import (
                QMenu,
                QSystemTrayIcon,
            )

            icon = (self.windowIcon() or QIcon()).pixmap(32, 32)
            self._tray = QSystemTrayIcon(QIcon(icon), self)
            menu = QMenu()
            act_show = menu.addAction("Show AEGIS")
            act_show.triggered.connect(self._restore_from_tray)
            menu.addSeparator()
            act_quit = menu.addAction("Exit AEGIS (stop trading)")
            act_quit.triggered.connect(QApplication.quit)
            self._tray.setContextMenu(menu)
            self._tray.setToolTip("AEGIS — accrual running (click to restore)")
            self._tray.activated.connect(
                lambda reason: self._restore_from_tray()
                if reason == QSystemTrayIcon.Trigger
                else None
            )
            self._tray.show()
            self._tray.showMessage(
                "AEGIS still running",
                "Paper accrual continues in the background. "
                "Click this icon to restore the terminal.",
                QSystemTrayIcon.Information,
                4000,
            )
            return True
        except Exception as error:  # noqa: BLE001
            print("[TRAY] unavailable:", error)
            return False

    def _restore_from_tray(self):
        self.showNormal()
        self.activateWindow()