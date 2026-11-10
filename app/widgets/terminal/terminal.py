"""
AEGIS Professional Trading Terminal
"""

import logging
import math
import time

from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
)
from PySide6.QtCore import QThread, QTimer, Qt, QMetaObject
from PySide6.QtWidgets import QSystemTrayIcon

from app.layout.terminal_layout import TerminalLayout
from app.managers.module_manager import ModuleManager

from app.workers.terminal_worker import TerminalWorker

logger = logging.getLogger("aegis.terminal")

# Consecutive refresh failures before the operator is told once. The
# timer fires every 3s; a single blip is not worth an interruption, but
# a run of them means the panels are showing stale data and the operator
# has to know (2026-10-02: failures used to go to `print` only, so they
# were invisible in a windowed/packaged build).
FAIL_NOTIFY_AFTER = 5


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
        self._last_state_received_at = None
        self._consecutive_failures = 0
        self._failure_notified = False
        self.module.toolbar.paper_entry_requested.connect(self.open_paper_trade)
        self.module.toolbar.live_order_requested.connect(self.open_live_order)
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

        self.worker.failed.connect(self.on_refresh_failed)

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
        self._last_state_received_at = time.monotonic()
        # A successful build clears the failure streak. The portfolio
        # cards go back to live numbers here because the state they
        # receive carries available=True again.
        self._consecutive_failures = 0
        self._failure_notified = False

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
            # A stale approved-trading amount (balance moved, mode
            # changed, loss threshold crossed) gates the paper controls
            # off until the operator re-confirms. The snapshot carries
            # {} when fresh, {reason...} when stale.
            wallet_stale=bool(
                state.active_wallet
                and state.active_wallet.get("stale")
            ),
        )

        # =======================
        # Left Column - money + tracking
        # =======================

        self.module.portfolio.update_portfolio(
            state.portfolio,
            state.funding_goal,
            state.active_wallet,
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

        self.module.funnel.update_funnel(
            state.funnel
        )

        self.module.latency.update_latency(
            # Sourced from the sanctioned demo service, not from
            # execution.latency directly — app/widgets/ must not
            # import the execution layer.
            self.module.toolbar.demo_trading_service.latency_verdict()
        )

        self.module.uptime.update_snapshot(
            state.uptime
        )

        # =======================
        # Right Column - trading + positions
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

        self.module.closed_trades.update_closed(
            state.recently_closed,
            mode=getattr(state, "closed_trades_mode", None),
        )

    def on_refresh_failed(self, error):
        """A refresh raised: log it, and tell the operator if it persists.

        The worker still re-emits the last good state, so panels keep
        rendering instead of freezing - but what is on screen is now
        stale, and a panel that looks live is acted on. After a short
        streak we say so explicitly rather than letting the operator
        read old numbers as current.
        """
        self._consecutive_failures += 1
        logger.warning(
            "refresh failure %d: %s", self._consecutive_failures, error
        )
        if (
            self._consecutive_failures >= FAIL_NOTIFY_AFTER
            and not self._failure_notified
        ):
            self._failure_notified = True
            message = (
                "AEGIS could not complete %d refreshes in a row. The "
                "panels are showing the last good reading and it may be "
                "stale.\n\nLast error: %s"
                % (self._consecutive_failures, error)
            )
            try:
                tray = getattr(self, "_tray", None)
                if tray is not None:
                    tray.showMessage(
                        "AEGIS data feed degraded",
                        message,
                        QSystemTrayIcon.Warning,
                        6000,
                    )
                else:
                    print("[REFRESH DEGRADED]", message)
            except Exception:  # noqa: BLE001 - never trap the handler
                print("[REFRESH DEGRADED]", message)

    def on_kill_switch_engaged(self, note):
        """Operator-facing confirmation of the hard stop."""
        print()
        print("=" * 60)
        print("KILL SWITCH ENGAGED - EXECUTION HARD STOP")
        print(note)
        print("=" * 60)
        print()
        try:
            from PySide6.QtWidgets import QMessageBox

            QMessageBox.warning(self, "AEGIS Kill Switch", note)
        except Exception:  # noqa: BLE001 - headless contexts still get the print
            pass

    def open_live_order(self):
        """Review and, only after exact confirmation, submit one live order."""
        from PySide6.QtWidgets import QDialog, QMessageBox

        from app.widgets.terminal.live_order_dialog import LiveOrderDialog

        state = self._latest_state
        if state is None:
            QMessageBox.warning(self, "Live order unavailable", "No current terminal analysis is available.")
            return
        if self.module.toolbar.execution_mode_service.current() != "ANALYSIS":
            QMessageBox.warning(self, "Live order unavailable", "Switch to ANALYSIS mode before reviewing a real order.")
            return
        if (
            self._consecutive_failures
            or self._last_state_received_at is None
            or time.monotonic() - self._last_state_received_at > 10
        ):
            QMessageBox.warning(self, "Live order unavailable", "Terminal data is stale or refresh is failing. Wait for a fresh successful update.")
            return

        ai = state.ai
        verdict = (ai.verdict or {}).get("verdict") if ai else None
        if verdict not in {"EXECUTE", "HIGH CONVICTION", "GOOD"}:
            QMessageBox.warning(self, "Live order unavailable", "The current decision is not execution-ready; no order can be reviewed.")
            return
        mode = self.module.toolbar.trade_mode_service.current()
        if getattr(state, "trade_mode", None) != mode:
            QMessageBox.warning(
                self,
                "Live order unavailable",
                "The latest analysis was built for a different trade mode. Wait for a fresh update.",
            )
            return
        ticket = {
            "symbol": str(state.market.symbol or "").strip().upper(),
            "side": str(ai.side or "").strip().upper(),
            "lots": 1,
            "entry": ai.entry,
            "stop_loss": ai.stop_loss,
            "take_profit": ai.take_profit,
            "trade_mode": mode,
            "strategy": ai.strategy,
        }
        try:
            prices = [
                float(ticket[key])
                for key in ("entry", "stop_loss", "take_profit")
            ]
        except (TypeError, ValueError):
            prices = []
        if (
            ticket["side"] not in {"BUY", "SELL"}
            or len(prices) != 3
            or not all(math.isfinite(value) and value > 0 for value in prices)
        ):
            QMessageBox.warning(
                self,
                "Live order unavailable",
                "The decision is missing a valid side, entry, stop or target.",
            )
            return
        safety_service = self.module.toolbar.execution_safety_service
        permitted, reason = safety_service.live_order_scope(
            ticket["symbol"], mode, ticket["strategy"]
        )
        if not permitted:
            QMessageBox.warning(self, "Live order unavailable", reason)
            return

        phrase = safety_service.live_order_phrase(ticket)
        price_places = safety_service.live_order_price_precision(
            ticket["symbol"]
        )
        dialog = LiveOrderDialog(ticket, phrase, price_places, self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        if (
            self._consecutive_failures
            or self._last_state_received_at is None
            or time.monotonic() - self._last_state_received_at > 10
        ):
            QMessageBox.warning(self, "Live order expired", "Terminal data became stale while the ticket was open. Review a fresh ticket.")
            return
        try:
            result = safety_service.place_manual_live_order(
                ticket, dialog.confirmation
            )
        except Exception as error:
            logger.exception("manual live order refused or failed")
            QMessageBox.critical(self, "Live order not completed", str(error))
            return
        if result.get("audit_error"):
            QMessageBox.warning(
                self,
                "Live order submitted; audit warning",
                "The entry and exits were acknowledged, but the audit event "
                f"could not be recorded: {result['audit_error']}",
            )
            return
        QMessageBox.information(
            self,
            "Live order submitted",
            "The venue acknowledged the entry and both protective exits.\n\n"
            f"Entry: {result['entry'].get('order_id')}\n"
            f"Stop: {result['bracket']['stop_loss'].get('order_id')}\n"
            f"Target: {result['bracket']['take_profit'].get('order_id')}",
        )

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
                    "System tray unavailable - closing will stop the "
                    "app. (Set AEGIS_CLOSE_QUITS=1 to skip this dialog.)",
                )
            except Exception as error:  # noqa: BLE001 - never trap the close
                print("[CLOSE-TO-TRAY] failed:", error)

        self.stop_workers()
        super().closeEvent(event)

    def stop_workers(self):
        """Stop and join the refresh thread. Safe to call more than once.

        Qt aborts the process ("QThread: Destroyed while thread is still
        running") if a running QThread is destroyed, and that surfaces as a
        hard native crash: pythonw.exe, faulting module Qt6Core.dll,
        exception 0xc0000409, always at the same offset. The Windows event
        log shows those crashes going back to 2026-08-31, clustered around
        22:00 — which is when AEGIS_UptimeStop closes the app.

        A widget closeEvent is not enough on its own: quitting through the
        application (aboutToQuit) can tear the window down without every
        child widget seeing a close event. MainWindow.closeEvent and the
        application-level shutdown hook both call this instead.
        """
        if getattr(self, "_workers_stopped", False):
            return
        self._workers_stopped = True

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
            self._tray.setToolTip("AEGIS - accrual running (click to restore)")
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
