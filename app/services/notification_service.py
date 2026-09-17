"""
Desktop notification service.

The hub every alert flows through — paper trades opening/closing,
high-conviction verdicts, automation events, errors — so that when the
app ships as a windowed .exe, alerts surface as native OS
notifications instead of terminal prints nobody can see.

Backends (all optional, all failure-isolated):

- TrayNotifier    QSystemTrayIcon.showMessage — native Windows toast /
                  macOS banner. Requires a running QApplication; created
                  lazily and silently skipped in headless/test runs.
- LogNotifier     appends every notification to data/notifications.log
                  so alerts are auditable and greppable even when the
                  tray is unavailable.

Delivery is rate-limited per (title, message) pair so per-tick decision
streams cannot spam the OS notification center.
"""

from __future__ import annotations

import time
from datetime import datetime
from pathlib import Path

from core.paths import DATA_DIR
from typing import Callable, Dict, List

LOG_PATH = DATA_DIR / "notifications.log"
DEDUP_WINDOW_SECONDS = 60.0

LEVELS = ("info", "success", "warning", "critical")


class LogNotifier:
    """Append-only file backend; the always-available fallback."""

    def __init__(self, path: Path = LOG_PATH):
        self.path = Path(path)

    def deliver(self, title: str, message: str, level: str) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(f"{stamp} | {level.upper():8} | {title} | {message}\n")


class TrayNotifier:
    """Native OS notification via QSystemTrayIcon (created lazily)."""

    def __init__(self):
        self._tray = None

    def _ensure_tray(self):
        if self._tray is not None:
            return True
        try:
            from PySide6.QtWidgets import (
                QApplication,
                QSystemTrayIcon,
            )

            if QApplication.instance() is None:
                return False
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return False
            self._tray = QSystemTrayIcon()
            self._tray.show()
            return True
        except Exception:  # noqa: BLE001 - notifications must never crash
            self._tray = None
            return False

    # Qt message levels map 1:1 onto our levels.
    _ICONS = {"info": 1, "warning": 3, "critical": 4}

    def deliver(self, title: str, message: str, level: str) -> None:
        if not self._ensure_tray():
            return
        try:
            self._tray.showMessage(
                title,
                message,
                self._ICONS.get(level, 1),
                6000,   # milliseconds on screen
            )
        except Exception:  # noqa: BLE001
            pass


class NotificationService:
    """
    Fan-out hub with dedup. `add_backend` accepts any object with a
    `deliver(title, message, level)` method (or a bare callable).
    """

    def __init__(self):
        self._backends: List = []
        self._last_sent: Dict[tuple, float] = {}
        self._listeners: List[Callable] = []

    # ------------------------- wiring -------------------------

    def add_backend(self, backend) -> None:
        self._backends.append(backend)

    def add_listener(self, listener: Callable) -> None:
        """GUI hooks (in-app toasts) subscribe here."""

        self._listeners.append(listener)

    def clear_backends(self) -> None:
        self._backends.clear()

    # ------------------------- emit ---------------------------

    def notify(self, title: str, message: str, level: str = "info") -> bool:
        """
        Deliver one notification. Returns True when it was emitted,
        False when suppressed by the dedup window.
        """
        if level not in LEVELS:
            level = "info"
        key = (title, message)
        now = time.monotonic()
        last = self._last_sent.get(key)
        if last is not None and (now - last) < DEDUP_WINDOW_SECONDS:
            return False
        self._last_sent[key] = now

        for backend in self._backends:
            try:
                backend.deliver(title, message, level)
            except Exception as error:  # noqa: BLE001
                print("[NOTIFY BACKEND]", error)
        for listener in list(self._listeners):
            try:
                listener(title, message, level)
            except Exception as error:  # noqa: BLE001
                print("[NOTIFY LISTENER]", error)
        return True

    # ------------------- domain events ------------------------

    def trade_opened(self, position) -> None:
        self.notify(
            "PAPER TRADE OPENED",
            f"{position.symbol} {position.side} @ {position.entry_price} "
            f"(qty {position.remaining_quantity}, SL {position.stop_loss}, "
            f"TP {position.take_profit})",
            "info",
        )

    def trade_closed(self, position) -> None:
        pnl = float(getattr(position, "realized_pnl", 0.0) or 0.0)
        level = "success" if pnl > 0 else "warning"
        self.notify(
            "PAPER TRADE CLOSED",
            f"{position.symbol} closed ({position.close_reason}): "
            f"net PnL {pnl:+.2f}",
            level,
        )

    def high_conviction(self, decision) -> None:
        self.notify(
            "HIGH-CONVICTION SETUP",
            f"{decision.get('symbol', '')} {decision.get('side', '')} — "
            f"{decision.get('strategy', 'unknown')} "
            f"({decision.get('confidence', 0):.0f}% confidence, "
            f"entry {decision.get('entry')})",
            "critical",
        )

    def automation_event(self, message: str, level: str = "info") -> None:
        self.notify("AUTOMATION", message, level)

    def error(self, source: str, detail: str) -> None:
        self.notify(f"ERROR: {source}", detail, "critical")


notification_service = NotificationService()


def install_default_backends() -> None:
    """Wire log + tray backends exactly once at app startup."""
    if not notification_service._backends:
        notification_service.add_backend(LogNotifier())
        notification_service.add_backend(TrayNotifier())


# ---------------------------------------------------------------
# Event helpers the rest of the app calls (safe pre-startup: with no
# backends installed, notifications only go to listeners/no-op).
# ---------------------------------------------------------------


def notify_trade_opened(position) -> None:
    notification_service.trade_opened(position)


def notify_trade_closed(position) -> None:
    notification_service.trade_closed(position)


def notify_high_conviction(decision: dict) -> None:
    notification_service.high_conviction(decision)


def notify_error(source: str, detail: str) -> None:
    notification_service.error(source, detail)
