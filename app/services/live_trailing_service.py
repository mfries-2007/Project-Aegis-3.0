"""Tick-level trailing stop + trailing take-profit on the REAL-money path.

WHY THIS EXISTS
---------------
The operator's order (2026-10-29): *"wire them for real money then"*.

Until this module, trailing existed in exactly one place:
`app/services/demo_trading_service.py::_trail_position`, ON by default
for DEMO. The live path — `execution_safety_service.place_manual_
live_order()` — places one static bracket through
`OrderManager.attach_protective_exits()` and never returns to it, so a
real-money trade got a fixed stop and a fixed target for its whole life.
That is a setting-shaped gap, not a strategy gap: the tick-accurate math
(`decision/risk/adaptive_trailing.py`) and the journal hook
(`execution.live_journal.record_trail`) both already existed and neither
was ever called from the live side.

WHAT IT DOES
------------
Every `AEGIS_LIVE_TRAILING_SECONDS` (default 15), for each trade
`live_journal.open_trades()` reports:

  1. read the live quote;
  2. ask `adaptive_trailing` for the stop and target it wants NOW —
     the same pure-math module the engine's trade management publishes;
  3. act ONLY if a level improves by a full instrument tick, and only
     ever in the improving direction (BUY stops/targets rise, SELL's
     fall), so a level can never be ratcheted the wrong way;
  4. cancel the two existing exit legs and re-attach the bracket at the
     new levels, then rewrite the trade record with `record_trail`.

FAILURE POLICY — WHY CANCEL-THEN-ATTACH HAS A RESTORE PATH
----------------------------------------------------------
On this venue the exits are two separate resting orders, so moving one
means cancelling it first; cancelling both and failing to re-place would
leave a real position with NO stop, which is precisely the state a stop
exists to prevent. The demo path accepts a brief uncovered window and
notifies. Real money does not get that latitude, so on an attach failure
this service immediately tries to re-attach the PREVIOUS levels — putting
the position back under the stop it already had — and only if that also
fails does it notify loudly and write a TRAIL_FAILED note. Either way the
old ids are never reused as if they were still live: the venue has
forgotten them the moment the cancel was accepted.

SCOPE
-----
* Real orders only: refuses to run unless the execution environment
  reports `is_live`.
* Never opens, never resizes, never market-closes. It moves two resting
  exit orders. Every venue call goes through OrderManager, so the risk
  gate, the arming check and the audit trail all apply unchanged.
* Skipped entirely while the kill switch is engaged — at that point the
  safety layer owns the exits, and a cancel it cannot follow with an
  attach would strip the protection it is there to guarantee.

Usage:
    from app.services.live_trailing_service import live_trailing_service
    live_trailing_service.start()      # application.py, once at boot
    live_trailing_service.trail_once() # one synchronous pass (tests)
"""

from __future__ import annotations

import logging
import os
import threading
import time

logger = logging.getLogger("aegis.live_trailing")

# Opt-out, mirroring demo's AEGIS_DEMO_TRAILING. Trailing is a
# protection, so the safe default is ON; an operator who wants a static
# bracket says so rather than inheriting silence.
TRAILING_ENV = "AEGIS_LIVE_TRAILING"
INTERVAL_ENV = "AEGIS_LIVE_TRAILING_SECONDS"
DEFAULT_INTERVAL_SECONDS = 15

_CONTEXT = {"automation": "live_trailing"}


class LiveTrailingService:
    """Keep the exits of every open real-money trade behind price."""

    def __init__(self):
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self.last_action = "off"
        self.passes = 0
        self.moves = 0

    # -------------------------------------------------------------
    # Switches
    # -------------------------------------------------------------

    def enabled(self) -> bool:
        raw = os.environ.get(TRAILING_ENV, "1").strip().lower()
        return raw not in ("0", "false", "off", "no", "disabled")

    @staticmethod
    def interval() -> int:
        raw = os.environ.get(INTERVAL_ENV, "").strip()
        try:
            seconds = int(raw)
        except ValueError:
            return DEFAULT_INTERVAL_SECONDS
        return seconds if seconds > 0 else DEFAULT_INTERVAL_SECONDS

    def start(self) -> str:
        """Start the watch once. Idempotent; returns what happened."""
        if not self.enabled():
            self.last_action = f"disabled by {TRAILING_ENV}=0"
            return self.last_action
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                self.last_action = "already running"
                return self.last_action
            seconds = self.interval()
            self._thread = threading.Thread(
                target=self._watch,
                args=(seconds,),
                name="live-trailing-watch",
                daemon=True,
            )
            self._thread.start()
            self.last_action = f"watching every {seconds}s"
        logger.info("LIVE TRAILING: %s", self.last_action)
        print(f"[LIVE TRAILING] {self.last_action}")
        return self.last_action

    def _watch(self, interval: int) -> None:
        """Periodic pass. Every fault is survived: a trailing bug must
        never take the process down, and a watch that dies silently is
        indistinguishable from one that never started."""
        while True:
            try:
                self.trail_once()
            except Exception as error:  # noqa: BLE001
                logger.exception("live trailing pass failed: %s", error)
                self.last_action = f"error: {error}"
            time.sleep(interval)

    # -------------------------------------------------------------
    # One pass
    # -------------------------------------------------------------

    def trail_once(self) -> list[dict]:
        """Trail every open live trade once. Returns what moved."""
        if not self.enabled():
            return []
        if not self._may_act():
            return []

        from execution import live_journal

        trades = live_journal.open_trades()
        if not trades:
            self.passes += 1
            return []

        manager, price_of = self._session()
        if manager is None:
            return []

        moved = []
        for trade in trades:
            try:
                result = self._trail_trade(manager, price_of, trade)
            except Exception as error:  # noqa: BLE001 - one bad trade
                # must not stop the others being protected.
                logger.exception("trail failed for %s", trade.get("trade_id"))
                self.last_action = f"error: {trade.get('trade_id')}: {error}"
                result = None
            if result:
                moved.append(result)
        self.passes += 1
        return moved

    def _may_act(self) -> bool:
        """Real orders only, and never while the kill switch owns exits."""
        try:
            from app.services.execution_safety_service import (
                execution_safety_service,
            )
            from config.exec_policy import requested_env

            if requested_env() != "live":
                self.last_action = "skip: not the live environment"
                return False
            if execution_safety_service.is_engaged():
                self.last_action = "skip: kill switch engaged"
                return False
        except Exception:  # noqa: BLE001 - unknown means do not touch
            self.last_action = "skip: execution layer unreadable"
            return False
        return True

    def _session(self):
        """The live OrderManager and a price reader, or (None, None)."""
        try:
            from app.services.execution_safety_service import (
                execution_safety_service,
            )
            from exchange.ticker_service import TickerService

            manager = execution_safety_service._get_manager()
            if not getattr(manager.environment, "is_live", False):
                self.last_action = "skip: execution environment not live"
                return None, None
            ticker = TickerService()
            return manager, ticker.price
        except Exception as error:  # noqa: BLE001
            self.last_action = f"skip: no live session ({error})"
            return None, None

    # -------------------------------------------------------------
    # One trade
    # -------------------------------------------------------------

    def _trail_trade(self, manager, price_of, trade) -> dict | None:
        trade_id = trade.get("trade_id")
        symbol = trade.get("symbol")
        side = str(trade.get("side") or "").upper()
        stop = _num(trade.get("stop_loss"))
        target = _num(trade.get("take_profit"))
        entry = _num(trade.get("entry"))
        lots = int(trade.get("lots") or 0)

        if side not in ("BUY", "SELL") or not symbol:
            return None
        if entry <= 0 or stop <= 0 or lots < 1:
            return None

        price = _num(_safe(price_of, symbol))
        if price <= 0:
            self.last_action = f"skip {symbol}: no live quote"
            return None

        initial = _num(trade.get("initial_stop_loss")) or stop

        from decision.risk.adaptive_trailing import (
            trail_stop,
            trail_take_profit,
        )

        balance = _balance()
        new_stop = trail_stop(
            side, entry, price, stop, initial, symbol,
            balance=balance or None,
            quantity=_quantity(symbol, lots),
        )
        new_target = (
            trail_take_profit(side, entry, price, target, initial, symbol)
            if target
            else None
        )

        from config.instruments import tick_size

        tick = tick_size(symbol) or 0.0
        if tick <= 0:
            return None
        # trail_stop may propose a WORSE level (its validity clamp drops a
        # stop at/above the market), so improvement is decided HERE, by a
        # full tick on the improving side. This is the line that makes a
        # trailing stop a ratchet rather than a chase.
        sign = 1.0 if side == "BUY" else -1.0
        stop_moved = (
            new_stop is not None
            and sign * (float(new_stop) - stop) >= tick - 1e-12
        )
        target_moved = (
            new_target is not None
            and target
            and sign * (float(new_target) - target) >= tick - 1e-12
        )
        if not stop_moved and not target_moved:
            return None

        target_stop = float(new_stop) if stop_moved else stop
        target_target = float(new_target) if target_moved else target

        return self._replace_bracket(
            manager,
            trade,
            symbol=symbol,
            side=side,
            entry=entry,
            lots=lots,
            price=price,
            prior_stop=stop,
            prior_target=target,
            new_stop=target_stop,
            new_target=target_target,
            trade_id=trade_id,
        )

    def _replace_bracket(
        self,
        manager,
        trade,
        *,
        symbol,
        side,
        entry,
        lots,
        price,
        prior_stop,
        prior_target,
        new_stop,
        new_target,
        trade_id,
    ) -> dict | None:
        """Cancel both legs, re-attach at the new levels, journal it.

        On an attach failure the PREVIOUS levels are re-attached first;
        only if the restore also fails is the position left uncovered,
        and that case is notified and journaled rather than swallowed.
        """
        from execution import live_journal

        old_ids = [
            order_id
            for order_id in (
                trade.get("stop_order_id"),
                trade.get("take_profit_order_id"),
            )
            if order_id
        ]

        # Cancel first: two resting exit sets on one position is a
        # double-exit, and the venue accepts it happily.
        for order_id in old_ids:
            try:
                manager.cancel_order(symbol, order_id, context=_CONTEXT)
            except Exception as error:  # noqa: BLE001
                # A cancel that failed leaves the OLD legs live. Re-attach
                # would then stack a second set, so stop and report.
                self.last_action = f"{symbol}: cancel refused, not trailing"
                live_journal.record_note(
                    "TRAIL_FAILED",
                    {
                        "trade_id": trade_id,
                        "symbol": symbol,
                        "stage": "cancel",
                        "order_id": order_id,
                        "error": str(error),
                    },
                )
                return None

        def _attach(stop_price, target_price):
            return manager.attach_protective_exits(
                symbol,
                entry=entry,
                take_profit_price=target_price,
                stop_loss_price=stop_price,
                lots=lots,
                side=side,
                context=_CONTEXT,
            )

        try:
            bracket = _attach(new_stop, new_target)
        except Exception as attach_error:  # noqa: BLE001
            # Restore the stop the position already had before anything
            # else happens: uncovered is the one state that must not
            # persist.
            try:
                bracket = _attach(prior_stop, prior_target)
            except Exception as restore_error:  # noqa: BLE001
                live_journal.record_note(
                    "TRAIL_FAILED",
                    {
                        "trade_id": trade_id,
                        "symbol": symbol,
                        "stage": "restore",
                        "new_stop": new_stop,
                        "new_target": new_target,
                        "attach_error": str(attach_error),
                        "restore_error": str(restore_error),
                        "action": "POSITION MAY BE UNCOVERED - check by hand",
                    },
                )
                self.last_action = (
                    f"{symbol}: UNCOVERED after failed trail, check manually"
                )
                logger.error(
                    "live trail left %s uncovered: attach=%s restore=%s",
                    symbol, attach_error, restore_error,
                )
                print(f"[LIVE TRAILING] {self.last_action}")
                return None
            live_journal.record_note(
                "TRAIL_RESTORED",
                {
                    "trade_id": trade_id,
                    "symbol": symbol,
                    "stop_loss": prior_stop,
                    "take_profit": prior_target,
                    "attach_error": str(attach_error),
                },
            )
            self.last_action = f"{symbol}: trail refused, previous stop restored"
            return None

        stop_order_id = (bracket.get("stop_loss") or {}).get("order_id")
        target_order_id = (bracket.get("take_profit") or {}).get("order_id")
        if not stop_order_id or not target_order_id:
            live_journal.record_note(
                "TRAIL_FAILED",
                {
                    "trade_id": trade_id,
                    "symbol": symbol,
                    "stage": "unconfirmed_ids",
                    "bracket": bracket,
                },
            )
            self.last_action = f"{symbol}: venue did not confirm both exits"
            return None

        live_journal.record_trail(
            trade_id,
            prior_stop,
            prior_target,
            new_stop,
            new_target,
            stop_order_id=stop_order_id,
            take_profit_order_id=target_order_id,
            initial_stop_loss=trade.get("initial_stop_loss") or prior_stop,
            price=price,
        )
        self.moves += 1
        self.last_action = (
            f"trailed {symbol}: stop {prior_stop} -> {new_stop}, "
            f"target {prior_target} -> {new_target}"
        )
        logger.info("LIVE TRAIL: %s", self.last_action)
        return {
            "trade_id": trade_id,
            "symbol": symbol,
            "price": price,
            "prior_stop": prior_stop,
            "stop_loss": new_stop,
            "prior_target": prior_target,
            "take_profit": new_target,
        }

    # -------------------------------------------------------------
    # Status
    # -------------------------------------------------------------

    def status(self) -> dict:
        return {
            "enabled": self.enabled(),
            "interval_seconds": self.interval(),
            "running": bool(self._thread and self._thread.is_alive()),
            "passes": self.passes,
            "moves": self.moves,
            "last_action": self.last_action,
        }


def _num(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out


def _safe(fn, *args):
    try:
        return fn(*args)
    except Exception:  # noqa: BLE001 - a quote failure must not trail
        return None


def _balance() -> float:
    """Approved trading balance — the only balance the risk cap may see."""
    try:
        from app.services.active_wallet_service import active_wallet_service
        from execution.live_state import _wallet_available_balance
        from exchange.client import ExchangeClient

        payload = ExchangeClient().get_balances() or {}
        rows = payload.get("result") if isinstance(payload, dict) else payload
        return float(
            active_wallet_service.effective_balance(
                _wallet_available_balance(rows or [])
            )
        )
    except Exception:  # noqa: BLE001 - balance only feeds the loss cap
        return 0.0


def _quantity(symbol: str, lots: int) -> float | None:
    """Whole lots -> base quantity, so the loss cap sees real size.

    `spec.lot_size` is one lot's contract size (ETHUSD 1 lot = 0.01
    ETH), so the quantity the adaptive-trailing loss cap is handed is
    the size the venue would actually move.
    """
    try:
        from config.instruments import get_spec

        spec = get_spec(symbol)
        contract = getattr(spec, "lot_size", None)
        return float(lots) * float(contract) if contract else None
    except Exception:  # noqa: BLE001 - optional, adaptive_trailing copes
        return None


live_trailing_service = LiveTrailingService()
