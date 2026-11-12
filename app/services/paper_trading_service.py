"""Application facade for the Phase 8 paper-trading engine."""

import os
from pathlib import Path
from typing import Dict, Optional

from paper_trading.engine import PaperTradingEngine
from paper_trading.models import AccountSnapshot, PaperPosition
from paper_trading.storage import PaperTradeStorage


def configured_balance(default: float = 10_000.0) -> float:
    """Paper starting balance, from AEGIS_PAPER_BALANCE when it is set.

    The engine restores `balance = initial_balance + realised`, so this is
    the account's CAPITAL BASE, not a label: with the default 10_000 every
    percentage the book makes or loses is quoted against a balance nobody
    funded. The operator runs this account at a fixed size, so the value has
    to come from the launch path rather than from a code default.

    Unset, empty or nonsense keeps the historical default, so tests and every
    caller that passes an explicit balance behave exactly as before.
    """
    raw = (os.environ.get("AEGIS_PAPER_BALANCE") or "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    return value if value > 0 else default


def _notify_open(position) -> None:
    """Toast the opening; alert failures never break trading."""
    try:
        from app.services.notification_service import notify_trade_opened

        notify_trade_opened(position)
    except Exception as error:  # noqa: BLE001
        print("[NOTIFY OPEN]", error)


def _notify_closed(position) -> None:
    try:
        from app.services.notification_service import notify_trade_closed

        notify_trade_closed(position)
    except Exception as error:  # noqa: BLE001
        print("[NOTIFY CLOSE]", error)


class PaperTradingService:
    """Keep paper-account lifecycle operations out of GUI widgets."""

    def __init__(
        self,
        initial_balance: Optional[float] = None,
        fee_rate: Optional[float] = None,
        storage_path: Optional[Path] = None,
        max_margin_per_position: Optional[float] = None,
    ):
        if initial_balance is None:
            initial_balance = configured_balance()
        storage = (
            PaperTradeStorage(storage_path)
            if storage_path is not None
            else PaperTradeStorage()
        )
        self.engine = PaperTradingEngine(
            initial_balance=initial_balance,
            fee_rate=fee_rate,
            storage=storage,
            max_margin_per_position=max_margin_per_position,
            # Realised-fee capture (2026-10-04). The engine cannot
            # import execution/ itself (Phase 12), so the writer is
            # injected HERE, at the one place that is allowed to know
            # about both layers.
            #
            # The adapter shape matters: the engine's callbacks pass a
            # SINGLE flat fill, while the fee journal reader
            # (learning/realised_fee_tier._leg_row) expects a
            # per-leg SUMMARY carrying realised_rate, modelled_rate
            # and a notional total. Appending the engine's flat row
            # verbatim would produce a leg the reader cannot use -- a
            # silent no-op that looks like "no fees were measured".
            # capture() does the summarise+append, so the adapter is
            # just "one fill, one leg".
            fee_capture_open=self._capture_fee_leg,
            fee_capture_close=self._capture_fee_leg,
        )
        self._enabled = False
        self._close_listeners = []
        self._automation = None
        self._automation_enabled = False

    def _capture_fee_leg(self, **fill):
        """Ask the sanctioned execution-safety owner to journal one leg.

        This module may not import execution/ (Phase 12); the
        disconnection guard in tests/test_execution_safety.py enforces
        it. So the writer is reached through
        execution_safety_service, which is one of the sanctioned
        owners -- the same pattern as the demo service's
        `testnet_client()`.

        The unit conversion and the leg naming both happen on the far
        side of that boundary, in one place, so there is no second
        implementation to drift.
        """
        try:
            from app.services.execution_safety_service import (
                execution_safety_service,
            )

            return execution_safety_service.realised_fee_capture(**fill)
        except Exception:  # noqa: BLE001 - fee capture never breaks a trade
            return None

    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def open_candidate(
        self, candidate: Dict, quantity: float, **metadata
    ) -> PaperPosition:
        if not self._enabled:
            raise RuntimeError("paper trading is disabled")
        position = self.engine.open_candidate(
            candidate, quantity, **metadata
        )
        _notify_open(position)
        return position

    def update_price(
        self, symbol: str, price: float, timestamp: Optional[str] = None
    ) -> Optional[PaperPosition]:
        if not self._enabled:
            return None
        before = self.engine.positions.get(symbol)
        result = self.engine.update_price(symbol, price, timestamp)
        # Engine-managed SL/TP closes bypass close_position(); notify
        # listeners (e.g. the automation loss-streak guard) for them too.
        if before is not None and symbol not in self.engine.positions:
            self._notify_close(before)
            _notify_closed(before)
        return result

    def close_position(
        self, symbol: str, price: float, reason: str = "MANUAL"
    ) -> PaperPosition:
        if not self._enabled:
            raise RuntimeError("paper trading is disabled")
        position = self.engine.close_position(symbol, price, reason)
        self._notify_close(position)
        _notify_closed(position)
        return position

    def snapshot(self) -> AccountSnapshot:
        return self.engine.snapshot()

    def metrics(self) -> Dict:
        return self.engine.metrics()

    def session_report(self) -> Dict:
        return self.engine.session_report()

    def performance_report(self) -> Dict:
        return self.engine.performance_report()

    def validation_status(self, target_win_rate: float = 65.0) -> Dict:
        return self.engine.validation_status(target_win_rate=target_win_rate)

    def strategy_research(self) -> Dict:
        return self.engine.strategy_research()

    def strategy_efficiency(self) -> Dict:
        return self.engine.strategy_efficiency()

    def validation_report(self) -> Dict:
        return self.engine.validation_report()

    def partial_exit(self, symbol: str, quantity: float, price: float) -> PaperPosition:
        if not self._enabled:
            raise RuntimeError("paper trading is disabled")
        return self.engine.partial_exit(symbol, quantity, price)

    def move_break_even(self, symbol: str) -> PaperPosition:
        if not self._enabled:
            raise RuntimeError("paper trading is disabled")
        return self.engine.move_break_even(symbol)

    def trail_stop(self, symbol: str, new_stop: float) -> PaperPosition:
        if not self._enabled:
            raise RuntimeError("paper trading is disabled")
        return self.engine.trail_stop(symbol, new_stop)

    # -------------------------------------------------
    # Automation hook (see paper_trading.automation)
    # -------------------------------------------------

    def add_close_listener(self, listener) -> None:
        """Register a callable(position) notified when a position closes."""
        self._close_listeners.append(listener)

    def _notify_close(self, position) -> None:
        for listener in list(self._close_listeners):
            try:
                listener(position)
            except Exception as error:  # never break trading on a listener
                print("[PAPER CLOSE LISTENER]", error)

    def set_automation(self, enabled: bool, loss_provider=None) -> None:
        """Enable/disable deterministic paper automation (default off).

        loss_provider: optional object with record_loss()/record_win() shape
        (e.g. a RiskGate AccountStateProvider or a demo-side loss tracker).
        When wired, PAPER_SYSTEM close outcomes are reflected into this
        external loss counter, so the 3-loss halt the operator asked for can
        fire from the demo close path rather than only from the internal paper
        automation streak.
        """
        from paper_trading.automation import PaperAutomation

        if enabled and self._automation is None:
            self._automation = PaperAutomation(self)
            self.add_close_listener(self._automation.note_closed)
        self._automation_enabled = bool(enabled)
        if loss_provider is not None and self._automation is not None:
            self._automation._external_loss_provider = loss_provider

    def automation_enabled(self) -> bool:
        return self._automation_enabled

    def automation_tick(self, decision) -> object:
        """
        One automation pass (manage open position, maybe auto-enter).
        No-op unless automation is explicitly enabled.

        The operator's execution mode is deliberately NOT consulted:
        PAPER_SYSTEM accrual is a background data-collection layer that
        must run in every mode (ANALYSIS, PAPER, DEMO). Gating on the
        shared dropdown made viewing DEMO silently kill accrual
        (2026-09-26). The per-symbol one-position rule, the daily cap
        and the kill switch are the owners of what actually trades.
        """
        if not (self._automation_enabled and self._automation is not None):
            return None
        # PAPER_SYSTEM trades only the virtual account, in every mode.
        return self._automation.tick(decision, "PAPER")

    def execution_mode_snapshot(self) -> str:
        from app.services.trade_mode_service import execution_mode_service

        return execution_mode_service.current()


paper_trading_service = PaperTradingService()
