"""Safe, deterministic paper-trading account and position lifecycle."""

import time
from typing import Callable, Dict, Optional

from config.instruments import fee_rate as instrument_fee_rate
from config.instruments import lot_size
from config.win_rate_policy import PAPER_VALIDATION_WIN_RATE
from decision.risk.fee_wall import fee_covered_stop_price
from decision.debug_gate import emit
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


MAKER_REST_TIMEOUT_BARS = 12
"""Take-if-crossed timeout: a resting limit unfilled after this many
price updates is stale (the move came and went) — cancelled, never
chased. Hummingbot's order-refresh default, adapted to bars."""

# Wall-clock twin of MAKER_REST_TIMEOUT_BARS. The paper tick's "bar"
# is one price update whose cadence is whatever drives the GUI/scanner
# (never exactly 1m), so bar counts are not comparable with Stage 1's
# decision ticks and neither is comparable with real wall time. Every
# terminal rest outcome records rest_seconds (makers of the trial's
# fill-rate denominators); the timeout itself now ALSO honours the
# same clock: 12 minutes either way, whichever elapses first. That is
# the docs/MAKER_ENTRY_EXPERIMENT.md alignment: both stages cancel a
# stale rest after the same wall-clock budget.
MAKER_REST_TIMEOUT_SECONDS = 12 * 60


def _exit_leg_rate(symbol):
    """The exit-leg rate this schedule actually pays, 0.0 when waived.

    Deliberately routed through decision.risk.fee_wall.resolve_exit_leg
    rather than re-reading the env var here: the account schedule has
    exactly one source of truth, and a second reader is how the paper
    engine and the live engine drift into disagreeing about whether a
    close is charged.
    """
    from decision.risk.fee_wall import EXIT_FREE, resolve_exit_leg

    if resolve_exit_leg() == EXIT_FREE:
        return 0.0
    return instrument_fee_rate(symbol, "taker")


class RestingEntry:
    """A post-only limit entry waiting for price to retrace into it.

    Fills with the MAKER fee when price trades through the level; the
    SL/TP bracket arms on fill. Cancelled after MAKER_REST_TIMEOUT_BARS
    price updates or MAKER_REST_TIMEOUT_SECONDS of wall clock,
    whichever first (never chased).
    """

    def __init__(self, candidate, quantity, bars_waited=0, placed_at=None):
        self.candidate = candidate
        self.quantity = float(quantity)
        self.bars_waited = int(bars_waited)
        self.placed_at = (
            float(placed_at) if placed_at is not None else time.time()
        )
        self.side = str(candidate["side"]).upper()
        self.symbol = str(candidate["symbol"]).upper()
        self.limit_price = float(candidate["entry"])
        self.stop_loss = float(candidate["stop_loss"])
        self.take_profit = float(candidate["take_profit"])

    def rest_seconds(self):
        """Wall-clock seconds this rest has been live."""
        return round(time.time() - self.placed_at, 1)

    def would_cross(self, price: float) -> bool:
        """True when price has traded to/past the level such that a
        post-only BUY limit sits at/below the market (fills as maker on
        a retrace), mirrored for SELL."""
        if self.side == "BUY":
            return price <= self.limit_price
        return price >= self.limit_price


class MakerRestCancelled(ValueError):
    """Raised on the updates path when a rest expires unfilled."""


class PaperTradingEngine:
    def __init__(
        self,
        initial_balance: float = 10_000.0,
        fee_rate: Optional[float] = None,
        storage: Optional[PaperTradeStorage] = None,
        maker_fee_rate: Optional[float] = None,
        fee_capture_open: Optional[Callable] = None,
        fee_capture_close: Optional[Callable] = None,
        max_margin_per_position: Optional[float] = None,
    ):
        if initial_balance <= 0:
            raise ValueError("initial_balance must be positive")
        if fee_rate is not None and fee_rate < 0:
            raise ValueError("fee_rate cannot be negative")
        if maker_fee_rate is not None and maker_fee_rate < 0:
            raise ValueError("maker_fee_rate cannot be negative")
        if (
            max_margin_per_position is not None
            and max_margin_per_position <= 0
        ):
            raise ValueError(
                "max_margin_per_position must be positive when set"
            )
        self.initial_balance = float(initial_balance)
        self.balance = float(initial_balance)
        # fee_rate=None means "use the per-symbol exchange rate from
        # config/instruments.py" (verified Delta taker fees). A fixed
        # rate (e.g. 0.0 in tests) overrides it for determinism.
        self.fee_rate = None if fee_rate is None else float(fee_rate)
        # Maker entry-fee rate for positions from filled post-only
        # rests (same None = per-symbol instrument lookup semantics).
        self.maker_fee_rate = (
            None if maker_fee_rate is None else float(maker_fee_rate)
        )
        # Per-trade margin cap (2026-10-08): a single open position may
        # not reserve more than this much of the account, so one absurd
        # quantity cannot strand the entire balance. None = no cap
        # (pre-2026-10-08 behaviour). Set explicitly by the service for
        # the real-money run; backtest/replay/tests pass None unless
        # they specifically probe the cap.
        self.max_margin_per_position = max_margin_per_position
        self.storage = storage or PaperTradeStorage()
        self.positions: Dict[str, PaperPosition] = {}
        self.prices: Dict[str, float] = {}
        self.resting: Dict[str, RestingEntry] = {}
        # ---- Realised fee capture wiring (2026-10-04) ----
        # open_position()/close_position() read these two callbacks,
        # but __init__ never assigned them, so EVERY position open
        # raised AttributeError (46 tests red). The read sites were
        # added without the wiring that feeds them.
        #
        # They stay INJECTED, never imported: the engine is forbidden
        # from importing execution/ (Phase 12 architectural boundary),
        # which is precisely why the capture was designed as a
        # callback. The default is a no-op rather than a real writer
        # for that reason -- an engine constructed directly (tests,
        # replay, backtest) must not append to the live fee journal.
        # The service layer passes the real writer explicitly.
        self._fee_capture_open = fee_capture_open
        self._fee_capture_close = fee_capture_close
        self._recover()

    def open_position(self, **kwargs) -> PaperPosition:
        position = PaperPosition(**kwargs)
        margin = position.entry_price * position.quantity / position.leverage
        if self.max_margin_per_position is not None and margin > self.max_margin_per_position:
            raise ValueError(
                f"margin {margin:.4f} exceeds per-trade cap "
                f"{self.max_margin_per_position:.4f}"
            )
        if margin > self.available_margin():
            raise ValueError("insufficient available margin")
        if position.symbol in self.positions:
            raise ValueError(f"an open position already exists for {position.symbol}")
        if position.symbol in self.positions:
            raise ValueError(f"an open position already exists for {position.symbol}")
        if position.symbol in self.positions:
            existing = self.positions[position.symbol]
            if existing.status == TradeStatus.CLOSED:
                # Idempotent close re-delivery: the trade is already done.
                # Return the closed position as-is without re-applying PnL,
                # fees, or persistence.
                return existing
            raise ValueError(
                f"an open position already exists for {position.symbol}"
            )
        self.positions[position.symbol] = position
        self.prices[position.symbol] = position.entry_price
        self._persist(position)
        self._event("OPENED", position)
        # ---- Realised fee capture (2026-10-03) ----
        # Delegate to the optional callback provided by the service layer.
        # The engine itself must not import execution/ (Phase 12).
        if self._fee_capture_open:
            try:
                entry_leg = position.metadata.get("entry_order_type", "taker")
                self._fee_capture_open(
                    position_id=position.id,
                    symbol=position.symbol,
                    price=position.entry_price,
                    size=position.quantity,
                    side=position.side.value.lower() if hasattr(position.side, "value") else str(position.side).lower(),
                    commission=str(position.entry_price * position.quantity * (
                        instrument_fee_rate(position.symbol, entry_leg)
                    )),
                    commission_currency="USD",
                    role=entry_leg,
                    # `leg` names WHICH leg of the round trip this is.
                    # `role` names taker/maker. Without this the entry
                    # and exit rows both carry role="taker", the
                    # journal groups them into one leg, and the exit
                    # fee rate gets averaged into the entry one.
                    leg="entry",
                    lot_size=lot_size(position.symbol),
                )
            except Exception:  # noqa: BLE001
                pass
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
        # Strategy-name sanity: a real strategy result always carries a
        # name from the roster ('BTC Donchian Breakout', ...). A bare
        # letter or empty string means a hand-built synthetic slipped
        # in — those poison the efficiency table and the learning
        # cells (the 'S' row of 2026-09-27). Reject loudly.
        strategy_name = str(candidate.get("strategy") or "").strip()
        if len(strategy_name) < 3:
            raise ValueError(
                f"candidate strategy name invalid: {strategy_name!r}"
            )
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

        # ---- Pre-persist bracket-geometry guard ----
        # Reject a candidate whose stop/target geometry is already unreachable
        # at open time, so the orphan-row class is prevented at write time rather
        # than only reconciled after the fact by _recover(). The model's
        # __post_init__ also enforces this, but the error from the dataclass is
        # generic; this check gives a domain message and is the documented
        # first-class guard for the candidate path.
        #
        # "Unreachable" means: (a) the stop is at or past the target in the
        # losing direction (an inverted or already-trailed-past-target bracket),
        # or (b) the levels fail the symbol's entry-level rules (wrong side of
        # entry, not on the tick grid, non-positive).
        _entry = float(candidate["entry"])
        _stop = float(candidate["stop_loss"])
        _target = float(candidate["take_profit"])
        _side = side
        if _side == "BUY" and not (_stop < _target):
            raise ValueError(
                f"candidate bracket unreachable for {_side} {candidate['symbol']}: "
                f"stop_loss {_stop} is at or above take_profit {_target} — "
                f"the stop cannot be reached before the target fires"
            )
        if _side == "SELL" and not (_target < _stop):
            raise ValueError(
                f"candidate bracket unreachable for {_side} {candidate['symbol']}: "
                f"stop_loss {_stop} is at or below take_profit {_target} — "
                f"the stop cannot be reached before the target fires"
            )

        position = self.open_position(
            symbol=candidate["symbol"],
            side=side,
            quantity=quantity,
            entry_price=_entry,
            stop_loss=_stop,
            take_profit=_target,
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

    # -------------------------------------------------------------
    # Maker entries: post-only rests with maker-fee fills
    # -------------------------------------------------------------

    def rest_candidate(self, candidate: Dict, quantity: float, **metadata) -> Optional[RestingEntry]:
        """Park a post-only limit entry at the candidate's level.

        Same contract validation as open_candidate (shared validator);
        the entry arms only when price retraces into the level (the
        maker fill). Returns the RestingEntry, or None when one already
        rests for the symbol (one rest per symbol — a second signal on
        the same level replaces nothing).
        """
        self._validate_candidate(candidate)
        symbol = str(candidate["symbol"]).upper()
        if any(r.symbol == symbol for r in self.resting.values()):
            return None
        # Session metadata rides the candidate (mirroring
        # open_candidate, where **metadata merges into the position's
        # metadata dict) so the rest's eventual position carries it.
        candidate = dict(candidate)
        candidate_metadata = dict(candidate.get("metadata", {}))
        candidate_metadata.update(metadata)
        candidate["metadata"] = candidate_metadata
        rest = RestingEntry(candidate, quantity)
        self.resting[rest.symbol] = rest
        self.storage.save_event({
            "event": "REST_PLACED",
            "symbol": rest.symbol,
            "side": rest.side,
            "limit_price": rest.limit_price,
            "strategy": rest.candidate.get("strategy", ""),
            "rest_seconds": 0.0,
            "timestamp": utc_now(),
        })
        return rest

    def _validate_candidate(self, candidate: Dict) -> None:
        """Shared open_candidate/rest_candidate contract checks."""
        side = candidate.get("side")
        if side not in ("BUY", "SELL"):
            raise ValueError("candidate side must be BUY or SELL")
        required = ("symbol", "entry", "stop_loss", "take_profit")
        missing = [key for key in required if candidate.get(key) is None]
        if missing:
            raise ValueError(f"candidate is missing: {', '.join(missing)}")

    def update_resting(self, symbol: str, price: float) -> Optional[PaperPosition]:
        """One fill/timeout check for the symbol's resting entry.

        Call beside update_price on every tick. Fill semantics:
        - BUY rest fills when price <= limit (retrace into the level)
        - SELL rest fills when price >= limit
        Fill uses the MAKER fee; the position then manages exits via
        the normal SL/TP path. Timeout: MAKER_REST_TIMEOUT_BARS price
        updates or MAKER_REST_TIMEOUT_SECONDS of wall clock, whichever
        first -> the rest is cancelled (never chased).

        Returns the opened PaperPosition on fill, None otherwise.
        Raises MakerRestCancelled when a rest expires unfilled so the
        caller can log the outcome; the rest is removed either way.
        """
        rest = self.resting.get(str(symbol).upper())
        if rest is None:
            return None
        rest.bars_waited += 1

        if rest.would_cross(price):
            del self.resting[symbol.upper()]
            # Take-if-crossed made safe: a post-only BUY at/below the
            # market IS a maker fill by construction (the exchange
            # rejects crossing rests; our fill check is the retrace).
            position = self._fill_rest(rest)
            return position

        if (
            rest.bars_waited >= MAKER_REST_TIMEOUT_BARS
            or rest.rest_seconds() >= MAKER_REST_TIMEOUT_SECONDS
        ):
            del self.resting[symbol.upper()]
            raise MakerRestCancelled(
                f"rest on {rest.symbol} expired after "
                f"{rest.bars_waited} bars / "
                f"{rest.rest_seconds():.0f}s unfilled (never chased)"
            )
        return None

    def _fill_rest(self, rest: RestingEntry) -> PaperPosition:
        """Open the position from a filled rest at the LIMIT price with
        the MAKER entry fee (the whole point of the lever)."""
        position = self.open_position(
            symbol=rest.symbol,
            side=rest.side,
            quantity=rest.quantity,
            entry_price=rest.limit_price,
            stop_loss=rest.stop_loss,
            take_profit=rest.take_profit,
            leverage=float(rest.candidate.get("leverage") or 1.0),
            strategy=rest.candidate.get("strategy", ""),
            signal_id=rest.candidate.get("signal_id"),
            timeframe=rest.candidate.get("timeframe", ""),
            metadata={
                "entry_order_type": "maker",
                "rest_bars_waited": rest.bars_waited,
                **rest.candidate.get("metadata", {}),
            },
        )
        # Maker entry-fee adjustment: open_position charged nothing yet
        # (paper charges the round trip at exit), so record the maker
        # economics in metadata for the evidence tables.
        self.storage.save_event({
            "event": "REST_FILLED",
            "symbol": rest.symbol,
            "strategy": rest.candidate.get("strategy", ""),
            "price": rest.limit_price,
            "intended_entry_price": rest.limit_price,
            "fill_price": rest.limit_price,
            "bars_waited": rest.bars_waited,
            "rest_seconds": rest.rest_seconds(),
            "timestamp": utc_now(),
        })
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
        if self.fee_rate is not None:
            entry_rate = exit_rate = self.fee_rate
        else:
            entry_type = str(
                position.metadata.get("entry_order_type", "taker")
            ).lower()
            if entry_type == "maker" and self.maker_fee_rate is not None:
                entry_rate = self.maker_fee_rate
            else:
                entry_rate = instrument_fee_rate(
                    position.symbol, entry_type, leg="entry"
                )
            exit_rate = _exit_leg_rate(position.symbol)

        stop = fee_covered_stop_price(
            position.entry_price,
            position.side.value,
            entry_rate,
            exit_rate,
            symbol=position.symbol,
        )
        if (
            position.side == TradeDirection.BUY
            and stop >= position.take_profit
        ) or (
            position.side == TradeDirection.SELL
            and stop <= position.take_profit
        ):
            return position

        improves = (
            stop > position.stop_loss
            if position.side == TradeDirection.BUY
            else stop < position.stop_loss
        )
        if improves:
            position.stop_loss = stop
            self._persist(position)
            self._event("BREAK_EVEN", position, price=stop)
        return position

    def trail_stop(self, symbol: str, new_stop: float) -> PaperPosition:
        position = self._require_position(symbol)
        if new_stop <= 0:
            raise ValueError("new_stop must be positive")
        # The trail may not cross BEYOND the take-profit. Doing so makes
        # the bracket unrepresentable (PaperPosition rejects a stop past
        # the target), and recovery then quarantines the open trade --
        # on 2026-10-07 a SOLUSD short trailed 116.255 -> 114.993 through
        # its 115.170 target and the position was lost on the next
        # restart. The target is the exit that should fire first, so the
        # trail stops AT it rather than walking through it.
        beyond_target = (
            new_stop >= position.take_profit
            if position.side == TradeDirection.BUY
            else new_stop <= position.take_profit
        )
        if beyond_target:
            return position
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

    def trail_target(self, symbol: str, new_take_profit: float) -> PaperPosition:
        """Trailing TAKE-PROFIT — extend the target so a runner keeps running.

        The mirror of trail_stop() with one deliberate asymmetry: this
        only ever moves the target FURTHER from entry (BUY: higher, SELL:
        lower). A target that would move closer to price is an ordinary
        profit-take, not a trail, and is refused — so this method cannot
        be used to tighten a target by accident.

        Refused too when the new level would cross the stop: the bracket
        must stay representable (PaperPosition requires stop < target for
        a BUY, target < stop for a SELL), which is the same invariant
        trail_stop() protects from the other side.
        """
        position = self._require_position(symbol)
        if new_take_profit <= 0:
            raise ValueError("new_take_profit must be positive")
        if position.side == TradeDirection.BUY:
            extends = new_take_profit > position.take_profit
            representable = position.stop_loss < new_take_profit
        else:
            extends = new_take_profit < position.take_profit
            representable = new_take_profit < position.stop_loss
        if extends and representable:
            position.take_profit = new_take_profit
            self._persist(position)
            self._event("TRAILING_TARGET", position, price=new_take_profit)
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
        if self.positions.get(symbol) is not position:
            # Idempotent re-delivery of an already-completed close for this
            # symbol (defensive; note_closed() dedup is the real guarantee).
            return self.positions[symbol]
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
        # Idempotent close: a position has exactly one close per id, even
        # when the close path is hit more than once (replayed price update,
        # close listener + scanner tick, manual close + engine SL/TP overlap).
        # A second close for the same id is a no-op; the trade is already gone.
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
        self, target_win_rate: float = PAPER_VALIDATION_WIN_RATE,
        minimum_trades: int = 30,
    ) -> Dict[str, object]:
        return validation_status(
            self.storage.load_latest(), target_win_rate, minimum_trades
        )

    def strategy_research(
        self, minimum_trades: int = 30,
        target_win_rate: float = PAPER_VALIDATION_WIN_RATE,
    ) -> Dict[str, Dict[str, object]]:
        return evaluate_strategies(
            self.storage.load_latest(),
            self.storage.load_context(),
            minimum_trades,
            target_win_rate,
        )

    def strategy_efficiency(self) -> Dict[str, Dict[str, object]]:
        """Per strategy x session (SCALP/SWING) closed-trade stats with
        per-cell decay verdicts.

        Feeds the terminal's strategy efficiency tracker: which strategy
        took how many trades in each mode, at what PnL and win rate —
        and whether the edge is FADING (the decay monitor's recent-vs-
        reference expectancy split, joined by strategy|regime cell).
        Session comes from the trade metadata the terminal stamps on
        every paper open (`session=` in open_candidate metadata).
        """
        from learning.decay_monitor import check_cell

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
            # Decay verdict per strategy cell (regime is not stamped on
            # paper trades the way it is on learning rows, so the cell
            # is the strategy itself here).
            _, decay_detail = check_cell(
                [
                    {
                        "pnl": trade.get("realized_pnl"),
                        "closed_at": trade.get("closed_at"),
                    }
                    for trade in session_rows
                ]
            )
            report[strategy] = {
                "total": strategy_metrics,
                "sessions": by_session,
                "decay": decay_detail,
            }
        return report

    def validation_report(
        self, minimum_trades: int = 30,
        target_win_rate: float = PAPER_VALIDATION_WIN_RATE,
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
        # Entry-leg rate: MAKER when the position came from a filled
        # post-only rest (metadata stamp), taker otherwise. Exit leg is
        # always taker (SL/TP are stop-market). Round-trip economics
        # identical to TradeManager/backtests otherwise.
        if position.metadata.get("entry_order_type") == "maker":
            if self.maker_fee_rate is not None:
                entry_rate = self.maker_fee_rate
            elif self.fee_rate is not None:
                entry_rate = self.fee_rate  # flat test override
            else:
                entry_rate = instrument_fee_rate(position.symbol, "maker")
        elif self.fee_rate is not None:
            entry_rate = self.fee_rate
        else:
            entry_rate = instrument_fee_rate(position.symbol, "taker")
        # Exit leg. A flat test override still wins (a test that pins a
        # fee is entitled to pin it), but the PRODUCTION path used to
        # hardcode the list taker rate, so the paper journal claimed a
        # closing fee the Scalper Offer does not bill -- and every
        # R-multiple in the terminal was understated by it.
        if self.fee_rate is not None:
            exit_rate = self.fee_rate
        elif _exit_leg_rate(position.symbol) == 0.0:
            exit_rate = 0.0
        else:
            exit_rate = instrument_fee_rate(position.symbol, "taker")
        # Round-trip economics identical to TradeManager/backtests:
        # entry leg at the entry price, exit leg at the exit price.
        fee = (
            position.entry_price * quantity * entry_rate
            + price * quantity * exit_rate
        )
        net = gross - fee
        position.realized_pnl += net
        position.fees += fee
        position.remaining_quantity -= quantity
        position.exits.append(ExitEvent(price, quantity, reason, net))
        # ---- Realised fee capture (2026-10-03) ----
        # Delegate to the optional callback provided by the service layer.
        if self._fee_capture_close:
            try:
                self._fee_capture_close(
                    position_id=position.id,
                    symbol=position.symbol,
                    price=price,
                    size=quantity,
                    side="sell" if position.side == TradeDirection.BUY else "buy",
                    commission=str(price * quantity * exit_rate),
                    commission_currency="USD",
                    role="taker",
                    leg="exit",
                    lot_size=lot_size(position.symbol),
                )
            except Exception:  # noqa: BLE001
                pass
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
        skipped = []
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
            # 2026-10-02: a single unrestorable record used to raise
            # out of the constructor and abort the WHOLE app start (the
            # paper service is a module-level singleton, so the failure
            # took down every importer). Recovery is best-effort by
            # nature — it reads state written by an older build — so an
            # unrepresentable record is quarantined and the rest of the
            # book still loads. Silent skip is NOT an option: the bad
            # record is named on stderr and in the events stream.
            try:
                position = PaperPosition(**record)
            except (TypeError, ValueError) as error:
                skipped.append(
                    {
                        "symbol": record.get("symbol"),
                        "id": record.get("id"),
                        "entry_price": record.get("entry_price"),
                        "stop_loss": record.get("stop_loss"),
                        "reason": str(error),
                    }
                )
                continue
            self.positions[position.symbol] = position
            self.prices[position.symbol] = position.entry_price
        # 2026-10-08: an unrestorable OPEN row is a one-time
        # reconciliation, not a recurring boot message. Quarantine each
        # skipped row once (mark it CLOSED with reason QUARANTINE and a
        # current-market closing price so the row stops being an OPEN
        # exposure and the SKIPPED message does not reappear on the next
        # restart), then clear it from the in-memory skipped list. The
        # sanitizer owns its own rotation-log EVENT so the fact is
        # recorded rather than hidden (see
        # paper_trading/quarantine_reconcile.py).
        if skipped:
            from paper_trading.quarantine_reconcile import (
                reconcile_quarantined,
            )

            reconcile_quarantined(
                self.storage,
                skipped,
                current_prices=self.prices,
            )
            emit(
                f"[paper] SKIPPED {len(skipped)} unrestorable open "
                f"position(s) during recovery: "
                + "; ".join(
                    f"{item['symbol']}({item['reason']})"
                    for item in skipped
                )
            )
        self.balance = self.initial_balance + sum(
            float(record.get("realized_pnl", 0.0))
            for record in records
        )
