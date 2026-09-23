"""Safe, deterministic paper-trading account and position lifecycle."""

from typing import Dict, Optional

from config.instruments import fee_rate as instrument_fee_rate
from paper_trading.metrics import (
    calculate_metrics,
    group_by_session,
    group_by,
    validation_status,
)
from paper_trading.context import json_safe
from paper_trading.strategy_research import evaluate_strategies
from paper_trading.models import (
    AccountSnapshot,
    ExitEvent,
    PaperPosition,
    TradeDirection,
    TradeStatus,
    utc_now,
)
from paper_trading.storage import PaperTradeStorage


class PaperTradingEngine:
    def __init__(
        self,
        initial_balance: float = 10_000.0,
        fee_rate: Optional[float] = None,
        storage: Optional[PaperTradeStorage] = None,
    ):
        if initial_balance <= 0:
            raise ValueError("initial_balance must be positive")
        if fee_rate is not None and fee_rate < 0:
            raise ValueError("fee_rate cannot be negative")
        self.initial_balance = float(initial_balance)
        self.balance = float(initial_balance)
        # fee_rate=None means "use the per-symbol exchange rate from
        # config/instruments.py" (verified Delta taker fees). A fixed
        # rate (e.g. 0.0 in tests) overrides it for determinism.
        self.fee_rate = None if fee_rate is None else float(fee_rate)
        self.storage = storage or PaperTradeStorage()
        self.positions: Dict[str, PaperPosition] = {}
        self.prices: Dict[str, float] = {}
        self._recover()

    def open_position(self, **kwargs) -> PaperPosition:
        position = PaperPosition(**kwargs)
        if position.symbol in self.positions:
            raise ValueError(f"an open position already exists for {position.symbol}")
        margin = position.entry_price * position.quantity / position.leverage
        if margin > self.available_margin():
            raise ValueError("insufficient available margin")
        self.positions[position.symbol] = position
        self.prices[position.symbol] = position.entry_price
        self._persist(position)
        self._event("OPENED", position)
        return position

    def open_candidate(self, candidate: Dict, quantity: float, **metadata) -> PaperPosition:
        """Open only a candidate approved for execution by DecisionEngine."""
        if not candidate.get("execution_ready", False):
            raise ValueError("candidate is not execution-ready")
        side = candidate.get("side")
        if side not in ("BUY", "SELL"):
            raise ValueError("candidate side must be BUY or SELL")
        required = ("symbol", "entry", "stop_loss", "take_profit")
        missing = [key for key in required if candidate.get(key) is None]
        if missing:
            raise ValueError(f"candidate is missing: {', '.join(missing)}")
        candidate_metadata = dict(candidate.get("metadata", {}))
        candidate_metadata.update(metadata)
        source = str(
            candidate_metadata.pop(
                "source", candidate.get("source", "PAPER_MANUAL")
            )
        ).upper()
        if source not in {"PAPER_MANUAL", "PAPER_SYSTEM"}:
            raise ValueError(
                "candidate source must be PAPER_MANUAL or PAPER_SYSTEM"
            )
        candidate_metadata["source"] = source
        position = self.open_position(
            symbol=candidate["symbol"],
            side=side,
            quantity=quantity,
            entry_price=float(candidate["entry"]),
            stop_loss=float(candidate["stop_loss"]),
            take_profit=float(candidate["take_profit"]),
            leverage=float(candidate.get("leverage") or 1.0),
            strategy=candidate.get("strategy", ""),
            signal_id=candidate.get("signal_id"),
            timeframe=candidate.get("timeframe", ""),
            metadata=candidate_metadata,
        )
        self.storage.save_context({
            "trade_id": position.id,
            "source": source,
            "recorded_at": utc_now(),
            "symbol": position.symbol,
            "timeframe": position.timeframe,
            "strategy": position.strategy,
            "decision": json_safe(candidate),
            "market_snapshot": json_safe(candidate.get("market_snapshot", {})),
            "candles": json_safe(candidate.get("candles", [])),
            "indicators": json_safe(candidate.get("indicators", {})),
            "orderbook": json_safe(candidate.get("orderbook", {})),
            "risk": json_safe(candidate.get("risk", {})),
            "regime": json_safe(candidate.get("regime", {})),
        })
        return position

    def update_price(
        self, symbol: str, price: float, timestamp: Optional[str] = None
    ) -> Optional[PaperPosition]:
        if price <= 0:
            raise ValueError("price must be positive")
        self.prices[symbol] = price
        position = self.positions.get(symbol)
        if position is None:
            return None
        if position.side == TradeDirection.BUY:
            stop_hit = price <= position.stop_loss
            target_hit = price >= position.take_profit
        else:
            stop_hit = price >= position.stop_loss
            target_hit = price <= position.take_profit
        if stop_hit:
            return self.close_position(symbol, position.stop_loss, "STOP_LOSS", timestamp)
        if target_hit:
            return self.close_position(symbol, position.take_profit, "TAKE_PROFIT", timestamp)
        return position

    def partial_exit(
        self, symbol: str, quantity: float, price: float, reason: str = "PARTIAL_EXIT"
    ) -> PaperPosition:
        position = self._require_position(symbol)
        if quantity <= 0 or quantity >= position.remaining_quantity:
            raise ValueError("partial quantity must be positive and less than remaining quantity")
        net = self._record_exit(position, quantity, price, reason)
        self.balance += net
        self._persist(position)
        self._event("PARTIAL_EXIT", position, price=price, quantity=quantity)
        return position

    def move_break_even(self, symbol: str) -> PaperPosition:
        position = self._require_position(symbol)
        improves = (
            position.entry_price > position.stop_loss
            if position.side == TradeDirection.BUY
            else position.entry_price < position.stop_loss
        )
        if improves:
            position.stop_loss = position.entry_price
            self._persist(position)
            self._event("BREAK_EVEN", position, price=position.entry_price)
        return position

    def trail_stop(self, symbol: str, new_stop: float) -> PaperPosition:
        position = self._require_position(symbol)
        if new_stop <= 0:
            raise ValueError("new_stop must be positive")
        improves = (
            new_stop > position.stop_loss
            if position.side == TradeDirection.BUY
            else new_stop < position.stop_loss
        )
        if improves:
            position.stop_loss = new_stop
            self._persist(position)
            self._event("TRAILING_STOP", position, price=new_stop)
        return position

    def close_position(
        self, symbol: str, price: float, reason: str = "MANUAL",
        timestamp: Optional[str] = None,
    ) -> PaperPosition:
        position = self._require_position(symbol)
        net = self._record_exit(position, position.remaining_quantity, price, reason)
        position.status = TradeStatus.CLOSED
        position.exit_price = price
        position.closed_at = timestamp or utc_now()
        position.close_reason = reason
        self.balance += net
        del self.positions[symbol]
        self._persist(position)
        self._event("CLOSED", position, price=price)
        self.storage.save_context({
            "trade_id": position.id,
            "recorded_at": utc_now(),
            "outcome": {
                "status": position.status.value,
                "exit_price": price,
                "reason": reason,
                "realized_pnl": position.realized_pnl,
                "fees": position.fees,
                "closed_at": position.closed_at,
            },
        })
        self._journal_close(position)
        return position

    def _journal_close(self, position) -> None:
        """
        Step 2 (readiness doc): mirror the close into the hash-chained
        journal. Hardened: a journal failure never breaks trading, but
        prints so silence cannot hide data loss.
        """
        try:
            from paper_trading.journal_bridge import record_closed_position

            record_closed_position(position, storage=self.storage)
        except Exception as error:  # noqa: BLE001
            print("[JOURNAL BRIDGE]", error)

    def snapshot(self) -> AccountSnapshot:
        unrealized = sum(
            position.unrealized_pnl(self.prices.get(symbol, position.entry_price))
            for symbol, position in self.positions.items()
        )
        return AccountSnapshot(
            balance=self.balance,
            equity=self.balance + unrealized,
            available_margin=self.available_margin(),
            unrealized_pnl=unrealized,
            realized_pnl=self.balance - self.initial_balance,
            open_positions=len(self.positions),
        )

    def available_margin(self) -> float:
        reserved = sum(
            position.entry_price * position.remaining_quantity / position.leverage
            for position in self.positions.values()
        )
        return self.balance - reserved

    def metrics(self) -> Dict[str, float]:
        return calculate_metrics(self.storage.load_latest(), self.initial_balance)

    def session_report(self) -> Dict[str, Dict[str, float]]:
        return group_by_session(self.storage.load_latest())

    def performance_report(self) -> Dict[str, Dict[str, Dict[str, float]]]:
        trades = self.storage.load_latest()
        return {
            "by_symbol": group_by(trades, "symbol"),
            "by_strategy": group_by(trades, "strategy"),
            "by_timeframe": group_by(trades, "timeframe"),
            "by_session": self.session_report(),
        }

    def validation_status(
        self, target_win_rate: float = 75.0, minimum_trades: int = 30
    ) -> Dict[str, object]:
        return validation_status(
            self.storage.load_latest(), target_win_rate, minimum_trades
        )

    def strategy_research(
        self, minimum_trades: int = 30, target_win_rate: float = 75.0
    ) -> Dict[str, Dict[str, object]]:
        return evaluate_strategies(
            self.storage.load_latest(),
            self.storage.load_context(),
            minimum_trades,
            target_win_rate,
        )

    def strategy_efficiency(self) -> Dict[str, Dict[str, object]]:
        """Per strategy x session (SCALP/SWING) closed-trade stats.

        Feeds the terminal's strategy efficiency tracker: which strategy
        took how many trades in each mode, at what PnL and win rate.
        Session comes from the trade metadata the terminal stamps on
        every paper open (`session=` in open_candidate metadata).
        """
        trades = self.storage.load_latest()
        by_strategy = group_by(trades, "strategy")
        report: Dict[str, Dict[str, object]] = {}
        for strategy, strategy_metrics in by_strategy.items():
            session_rows = [
                trade
                for trade in trades
                if str(trade.get("strategy") or "unknown") == strategy
            ]
            by_session = group_by_session(session_rows)
            report[strategy] = {
                "total": strategy_metrics,
                "sessions": by_session,
            }
        return report

    def validation_report(
        self, minimum_trades: int = 30, target_win_rate: float = 75.0
    ) -> Dict[str, object]:
        """Consolidated Phase 8 validation report (see paper_trading.validation)."""
        from paper_trading.validation import build_validation_report

        return build_validation_report(
            self.storage.load_latest(),
            self.storage.load_context(),
            minimum_trades,
            target_win_rate,
        )

    def _require_position(self, symbol: str) -> PaperPosition:
        if symbol not in self.positions:
            raise ValueError(f"no open position for {symbol}")
        return self.positions[symbol]

    def _record_exit(
        self, position: PaperPosition, quantity: float, price: float, reason: str
    ) -> float:
        if price <= 0:
            raise ValueError("exit price must be positive")
        direction = 1 if position.side == TradeDirection.BUY else -1
        gross = (price - position.entry_price) * quantity * direction
        rate = (
            self.fee_rate
            if self.fee_rate is not None
            else instrument_fee_rate(position.symbol, "taker")
        )
        # Round-trip economics identical to TradeManager/backtests:
        # entry leg at the entry price, exit leg at the exit price.
        fee = (position.entry_price + price) * quantity * rate
        net = gross - fee
        position.realized_pnl += net
        position.fees += fee
        position.remaining_quantity -= quantity
        position.exits.append(ExitEvent(price, quantity, reason, net))
        return net

    def _persist(self, position: PaperPosition) -> None:
        self.storage.save(position.to_dict())

    def _event(
        self, event_type: str, position: PaperPosition, **details
    ) -> None:
        self.storage.save_event({
            "event": event_type,
            "trade_id": position.id,
            "symbol": position.symbol,
            "timestamp": utc_now(),
            **details,
        })

    def _recover(self) -> None:
        records = self.storage.load_latest()
        for record in records:
            if record.get("status") != TradeStatus.OPEN.value:
                continue
            exits = [
                ExitEvent(**event) for event in record.get("exits", [])
            ]
            record = dict(record)
            record["side"] = record["side"]
            record["status"] = record["status"]
            record["exits"] = exits
            position = PaperPosition(**record)
            self.positions[position.symbol] = position
            self.prices[position.symbol] = position.entry_price
        self.balance = self.initial_balance + sum(
            float(record.get("realized_pnl", 0.0))
            for record in records
        )
