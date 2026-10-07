"""Typed models used by the paper-trading engine."""

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Dict, List, Optional
from uuid import uuid4


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TradeDirection(str, Enum):
    BUY = "BUY"
    SELL = "SELL"


class TradeStatus(str, Enum):
    OPEN = "OPEN"
    CLOSED = "CLOSED"


@dataclass
class ExitEvent:
    price: float
    quantity: float
    reason: str
    pnl: float
    timestamp: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class PaperPosition:
    symbol: str
    side: TradeDirection
    quantity: float
    entry_price: float
    stop_loss: float
    take_profit: float
    leverage: float = 1.0
    strategy: str = ""
    signal_id: Optional[str] = None
    timeframe: str = ""
    metadata: Dict[str, Any] = field(default_factory=dict)
    id: str = field(default_factory=lambda: uuid4().hex)
    opened_at: str = field(default_factory=utc_now)
    status: TradeStatus = TradeStatus.OPEN
    remaining_quantity: float = 0.0
    realized_pnl: float = 0.0
    fees: float = 0.0
    exit_price: Optional[float] = None
    closed_at: Optional[str] = None
    close_reason: Optional[str] = None
    exits: List[ExitEvent] = field(default_factory=list)

    def __post_init__(self) -> None:
        if isinstance(self.side, str):
            try:
                self.side = TradeDirection(self.side.upper())
            except ValueError as exc:
                raise ValueError("side must be BUY or SELL") from exc
        if isinstance(self.status, str):
            self.status = TradeStatus(self.status.upper())
        if self.remaining_quantity == 0.0:
            self.remaining_quantity = self.quantity
        if self.quantity <= 0:
            raise ValueError("quantity must be positive")
        if self.entry_price <= 0:
            raise ValueError("entry_price must be positive")
        if self.stop_loss <= 0 or self.take_profit <= 0:
            raise ValueError("stop_loss and take_profit must be positive")
        if self.leverage < 1.0:
            raise ValueError("leverage must be at least 1.0")
        # 2026-10-02: a TRAILED or break-even stop on a winning position
        # sits on the PROFIT side of entry (BUY stop above entry, SELL
        # stop below it). The old rule demanded stop_loss <= entry for a
        # BUY, which made that perfectly ordinary state unrepresentable:
        # paper_trading/engine.py's trail_stop() and move_break_even()
        # both write it, _persist() saved it, and then _recover() raised
        # "BUY levels must satisfy stop_loss <= entry < take_profit" on
        # the next restart — which took down every module importing
        # PaperTradingService (4 test files failed at COLLECTION, and
        # the app could not start).
        #
        # The real invariant is not "stop below entry" but "stop is on
        # the correct side of the CURRENT price action", i.e. the stop
        # must never be beyond the target in the losing direction:
        #   BUY   stop < take_profit   (a stop at/above the target would
        #                               be unreachable)
        #   SELL  stop > take_profit
        # A stop above entry on a BUY is a LOCKED PROFIT, not a bug —
        # see tests/test_paper_trailed_stop.py.
        if self.side == TradeDirection.BUY and not (
            self.stop_loss < self.take_profit
        ):
            raise ValueError(
                "BUY stop_loss must stay below take_profit "
                "(a stop at or above the target is unreachable)"
            )
        if self.side == TradeDirection.SELL and not (
            self.take_profit < self.stop_loss
        ):
            raise ValueError(
                "SELL stop_loss must stay above take_profit "
                "(a stop at or below the target is unreachable)"
            )

        # The stop as OPENED, preserved for trade management. Break-even
        # and the partial ladder must measure progress against the
        # ORIGINAL risk, not the current (possibly trailed) stop:
        # decision/exit_policy.py::managed_stop documents the same trap --
        # callers that track a position across candles must pass the
        # original risk, "or break-even collapses toward the entry as
        # the stop trails." setdefault keeps the first value across
        # _recover() reloads, so a trailed stop never becomes the datum.
        self.metadata.setdefault("initial_stop_loss", self.stop_loss)

    def unrealized_pnl(self, price: float) -> float:
        direction = 1 if self.side == TradeDirection.BUY else -1
        return (price - self.entry_price) * self.remaining_quantity * direction

    def to_dict(self) -> Dict[str, Any]:
        result = asdict(self)
        result["side"] = self.side.value
        result["status"] = self.status.value
        result["exits"] = [event.to_dict() for event in self.exits]
        return result


@dataclass
class AccountSnapshot:
    balance: float
    equity: float
    available_margin: float
    unrealized_pnl: float
    realized_pnl: float
    open_positions: int
    timestamp: str = field(default_factory=utc_now)

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
