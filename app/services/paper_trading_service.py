"""Application facade for the Phase 8 paper-trading engine."""

from pathlib import Path
from typing import Dict, Optional

from paper_trading.engine import PaperTradingEngine
from paper_trading.models import AccountSnapshot, PaperPosition
from paper_trading.storage import PaperTradeStorage


class PaperTradingService:
    """Keep paper-account lifecycle operations out of GUI widgets."""

    def __init__(
        self,
        initial_balance: float = 10_000.0,
        fee_rate: float = 0.0,
        storage_path: Optional[Path] = None,
    ):
        storage = (
            PaperTradeStorage(storage_path)
            if storage_path is not None
            else PaperTradeStorage()
        )
        self.engine = PaperTradingEngine(
            initial_balance=initial_balance,
            fee_rate=fee_rate,
            storage=storage,
        )
        self._enabled = False

    def enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def open_candidate(
        self, candidate: Dict, quantity: float, **metadata
    ) -> PaperPosition:
        if not self._enabled:
            raise RuntimeError("paper trading is disabled")
        return self.engine.open_candidate(candidate, quantity, **metadata)

    def update_price(
        self, symbol: str, price: float, timestamp: Optional[str] = None
    ) -> Optional[PaperPosition]:
        if not self._enabled:
            return None
        return self.engine.update_price(symbol, price, timestamp)

    def close_position(
        self, symbol: str, price: float, reason: str = "MANUAL"
    ) -> PaperPosition:
        if not self._enabled:
            raise RuntimeError("paper trading is disabled")
        return self.engine.close_position(symbol, price, reason)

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

    def learning_dataset(self) -> Dict:
        return self.engine.learning_dataset()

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


paper_trading_service = PaperTradingService()
