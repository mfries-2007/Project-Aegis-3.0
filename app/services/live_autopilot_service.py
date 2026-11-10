"""Unattended real-money autopilot (operator amendment 5b, 2026-10-29).

WHY THIS FILE EXISTS
--------------------
The live order path (`execution_safety_service.place_manual_live_order`)
refuses every opening order without a per-order confirmation phrase that
a human types into the review dialog. On 2026-10-29 the operator, asked
directly and told what the choice removes, approved an **unattended**
live autopilot. This module is that approval turned into code.

WHAT IT IS
----------
A very thin bridge: it takes the same `execution_ready` payload the
paper automation already receives, turns it into a ticket, and hands it
to the SAME sanctioned service a human would use - with `via` stamped so
an automatic order is never mistaken for a hand-placed one.

It deliberately re-implements nothing. Scope, caps, risk sizing, quote
staleness, kill switch, arm state, bracket attachment and the trade
journal all live in `place_manual_live_order`, so this file cannot make
any of them weaker by omission.

WHAT IT DOES NOT DO
-------------------
- **It does not persist.** There is no file, env var or setting that
  re-enables it. Every app session starts OFF and must be switched on
  again after the layer is armed. A durable enable artefact would have
  the wrong fail-safe polarity: one forgotten file keeping real money
  trading unattended across sessions is exactly what this repo has
  deliberately never built.
- **It does not widen scope.** `execution/live_scope.py` still decides
  which cells may open, matched on symbol + mode + strategy.
- **It does not size by guesswork.** Lots come from the same
  `risk.risk_engine.calculate_position_size` the gate will call, with
  the same balance and the same risk percentage.

The two stop rules the go-live plan promised (daily loss cap,
three-consecutive-loss stop) are enforced HERE, because they are session
policy rather than per-order risk, and the risk gate's own state does
not carry a daily equity peak for a live session.
"""

from __future__ import annotations

import threading
from datetime import datetime, timezone

# Stop rules from docs/GO_LIVE_2026_10_31.md "If GO" caps: daily loss
# cap and a 3-consecutive-loss stop. Both are session policy, measured
# on the live journal because that is the only record of REAL outcomes.
DAILY_LOSS_CAP_FRACTION = 0.05
MAX_CONSECUTIVE_LOSSES = 3


class LiveAutopilotService:
    """Decisions -> real-money orders, unattended, in-process only."""

    def __init__(self):
        self._enabled = False
        self._lock = threading.Lock()
        self.last_action = "off"
        self._session_trades = 0

    # -------------------------------------------------
    # Switches
    # -------------------------------------------------

    def is_enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, enabled: bool) -> str:
        """Toggle the autopilot. Refuses to arm on anything less than a
        live, armed, kill-switch-clear execution layer.

        AEGIS_EXEC_ENV is read exactly as the process has it. The app
        loads .env at startup (config.settings), so inside the trading
        app this is the same environment the order path will see.
        Anywhere else it reads unset and refuses - fail-closed, and
        deliberately so: a bare process is not the trading app and has
        no business deciding that real money should trade.
        """
        if enabled:
            from app.services.execution_safety_service import (
                execution_safety_service,
            )
            from config.exec_policy import LIVE_ALLOWED, requested_env

            if not LIVE_ALLOWED:
                note = "LIVE AUTOPILOT refused: LIVE_ALLOWED is False."
            elif requested_env() != "live":
                note = (
                    "LIVE AUTOPILOT refused: AEGIS_EXEC_ENV is not 'live' "
                    f"(got {requested_env()!r}); no real order path exists."
                )
            elif not execution_safety_service.is_armed():
                note = (
                    "LIVE AUTOPILOT refused: execution layer is not armed. "
                    "Set AEGIS_EXEC_ARMED=1 and press ARM first."
                )
            elif execution_safety_service.is_engaged():
                note = "LIVE AUTOPILOT refused: kill switch is engaged."
            else:
                note = ""
            if note:
                self.last_action = note
                print(note)
                return note

        with self._lock:
            self._enabled = bool(enabled)
            if self._enabled:
                self._session_trades = 0
        note = (
            "LIVE AUTOPILOT "
            f"{'ENABLED' if self._enabled else 'DISABLED'}"
            " (real money, in-process only - off again on restart)"
        )
        print("=" * 60)
        print(note)
        print("=" * 60)
        self.last_action = note
        return note

    def status(self) -> dict:
        from config.exec_policy import LIVE_ALLOWED, requested_env

        return {
            "enabled": self._enabled,
            "env": requested_env(),
            "LIVE_ALLOWED": LIVE_ALLOWED,
            "session_trades": self._session_trades,
            "last_action": self.last_action,
        }

    # -------------------------------------------------
    # The tick
    # -------------------------------------------------

    def tick(self, payload) -> dict | None:
        """One pass. Cheap and silent unless it can actually act.

        Every path is exception-safe: an autopilot fault must never
        break analysis for the symbols that are still only producing
        paper signals.
        """
        if not self._enabled:
            return None
        try:
            return self._tick_locked(payload)
        except Exception as error:  # noqa: BLE001 - never break analysis
            note = {"status": "error", "reason": str(error)}
            self.last_action = f"error: {error}"
            print("[LIVE AUTOPILOT]", error)
            self._note("ERROR", {"reason": str(error)})
            return note

    def _tick_locked(self, payload) -> dict | None:
        from app.services.execution_safety_service import (
            execution_safety_service,
        )

        if not execution_safety_service.is_armed():
            self._enabled = False
            return {"status": "disabled", "reason": "layer disarmed"}
        if execution_safety_service.is_engaged():
            self._enabled = False
            return {"status": "disabled", "reason": "kill switch engaged"}

        # Cheap early-out first: the vast majority of ticks are
        # rejections, and they must not pay for a venue round trip.
        if not payload.get("execution_ready"):
            return None
        if payload.get("low_confidence_refused") or not payload.get("valid"):
            self.last_action = "skipped: admission gate"
            return None

        symbol = str(payload.get("symbol") or "").strip().upper()
        mode = str(payload.get("trade_mode") or "").strip().upper()
        strategy = str(payload.get("strategy") or "")
        side = str(payload.get("side") or "").strip().upper()
        entry = _f(payload.get("entry"))
        stop_loss = _f(payload.get("stop_loss"))
        take_profit = _f(payload.get("take_profit"))

        # VENUE TICK GRID -- snap before anything derives a number the
        # operator's rule will approve. The decision engine hands back
        # raw computed levels (a testnet stop of 2240.1214285714286 on a
        # 0.05 grid, measured 2026-10-30), and the risk gate refuses any
        # entry or stop that is not on the grid: every order in
        # data/execution/events.jsonl died on "stop price not on tick
        # grid". Snapping HERE keeps the confirmation phrase, the gate's
        # view and the venue's payload on one set of numbers; the
        # stop<entry<target check below then still guards against a snap
        # that inverts the levels.
        from config.instruments import normalize_price

        entry = normalize_price(symbol, entry)
        stop_loss = normalize_price(symbol, stop_loss)
        take_profit = normalize_price(symbol, take_profit)

        # SCOPE FIRST. The order path enforces this too, but refusing
        # here keeps an out-of-scope candidate from ever reaching a
        # quote read, and the reason is recorded rather than raised.
        permitted, why = execution_safety_service.live_order_scope(
            symbol, mode, strategy
        )
        if not permitted:
            self.last_action = f"refused: outside live scope ({symbol}|{mode})"
            self._note(
                "SCOPE_REFUSED",
                {"symbol": symbol, "trade_mode": mode, "strategy": strategy,
                 "reason": why},
            )
            return {"status": "refused", "reason": "outside live scope"}

        if side not in ("BUY", "SELL") or not all(
            v and v > 0 for v in (entry, stop_loss, take_profit)
        ):
            self.last_action = "skipped: decision lacks valid levels"
            return None
        if side == "BUY" and not stop_loss < entry < take_profit:
            self.last_action = "skipped: BUY levels not stop<entry<target"
            return None
        if side == "SELL" and not take_profit < entry < stop_loss:
            self.last_action = "skipped: SELL levels not target<entry<stop"
            return None

        stop = self._session_stops()
        if stop:
            self._enabled = False
            self.last_action = f"HALTED: {stop}"
            self._note("HALT", {"reason": stop})
            print(f"[LIVE AUTOPILOT] {stop} - autopilot disabled")
            return {"status": "halted", "reason": stop}

        # The symbol under test is stashed for _open_live_trade(): the
        # test seam patches that method as `lambda self: ...`, so its
        # call signature has to stay argument-free.
        self._scanning_symbol = symbol
        if self._open_live_trade():
            self.last_action = "skipped: an open real-money position exists"
            return {"status": "skipped", "reason": "position open"}

        lots = execution_safety_service.live_order_lots(
            symbol, entry, stop_loss
        )
        if lots < 1:
            self.last_action = (
                "skipped: risk budget cannot fund one lot at this stop"
            )
            self._note(
                "NO_SIZE",
                {"symbol": symbol, "entry": entry, "stop_loss": stop_loss},
            )
            return {"status": "skipped", "reason": "cannot size one lot"}

        ticket = {
            "symbol": symbol,
            "side": side,
            "lots": lots,
            "entry": entry,
            "stop_loss": stop_loss,
            "take_profit": take_profit,
            "trade_mode": mode,
            "strategy": strategy,
        }
        confirmation = execution_safety_service.live_order_phrase(ticket)
        try:
            result = execution_safety_service.place_manual_live_order(
                ticket, confirmation, via="live_autopilot"
            )
        except Exception as error:  # noqa: BLE001 - one bad order must
            # not kill the loop; the refusal is recorded and the next
            # scan gets a fresh ticket rather than a stale one.
            self.last_action = f"refused: {error}"
            self._note("ORDER_REFUSED",
                       {"symbol": symbol, "reason": str(error)})
            print("[LIVE AUTOPILOT] refused:", error)
            return {"status": "refused", "reason": str(error)}

        self._session_trades += 1
        self.last_action = f"ORDERED {side} {lots}L {symbol} {strategy}"
        self._note("ORDER_PLACED",
                   {"symbol": symbol, "side": side, "lots": lots,
                    "strategy": strategy, "entry": entry,
                    "stop_loss": stop_loss, "take_profit": take_profit})
        print(f"[LIVE AUTOPILOT] {self.last_action}")
        return {"status": "ordered", "symbol": symbol, "lots": lots,
                "audit_error": result.get("audit_error")}

    # -------------------------------------------------
    # Session stop rules (go-live plan: daily cap + 3-loss stop)
    # -------------------------------------------------

    def _session_stops(self) -> str | None:
        """Daily-loss and consecutive-loss halt, read off the live
        journal - the only ledger of what real money actually did."""
        import json

        path = _index_path()
        if not path.exists():
            return None
        closes = []
        for line in path.read_text(encoding="utf-8",
                                   errors="replace").splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("event") == "CLOSE":
                closes.append(row)
        if not closes:
            return None

        net = [
            float((c.get("realized") or {}).get("net_pnl") or 0.0)
            for c in closes
        ]
        streak = 0
        for value in reversed(net):
            if value < 0:
                streak += 1
            else:
                break
        if streak >= MAX_CONSECUTIVE_LOSSES:
            return (
                f"{streak} consecutive losing live trades "
                f"(stop at {MAX_CONSECUTIVE_LOSSES})"
            )

        today = datetime.now(timezone.utc).date().isoformat()
        day_net = sum(
            float((c.get("realized") or {}).get("net_pnl") or 0.0)
            for c in closes
            if str(c.get("closed_at") or c.get("at") or "").startswith(today)
        )
        if day_net < 0:
            balance = self._balance()
            if balance > 0 and abs(day_net) >= DAILY_LOSS_CAP_FRACTION * balance:
                return (
                    f"daily loss cap hit: {day_net:.4f} of {balance:.2f} "
                    f"({abs(day_net) / balance * 100:.1f}% >= "
                    f"{DAILY_LOSS_CAP_FRACTION * 100:.0f}%)"
                )
        return None

    def _open_live_trade(self) -> bool:
        """True when the symbol under scan already holds a real-money leg.

        Per symbol, not overall: the operator's order (2026-10-30) is
        that XRP, DOGE and ETH stand side by side on the one approved
        allocation, so an open XRP leg must not silence the DOGE and ETH
        scanners. The symbol comes from `_scanning_symbol` (set by the
        caller) because the test seam patches this method with a
        zero-argument lambda. No symbol in hand = the old conservative
        behaviour: any open leg blocks.

        The gate's max_open_positions (one per live symbol) still bounds
        the total, and an unreadable journal still fails closed.
        """
        try:
            from execution import live_journal

            open_rows = live_journal.open_trades()
        except Exception:  # noqa: BLE001 - unknown is NOT flat, but a
            # journal read failure must not wedge the loop open either:
            # the risk gate's max_open_positions still refuses an
            # over-cap book, so failing closed here is covered.
            return True
        if not open_rows:
            return False
        wanted = str(getattr(self, "_scanning_symbol", "") or "").strip().upper()
        if not wanted:
            return True
        return any(
            str(row.get("symbol") or "").strip().upper() == wanted
            for row in open_rows
        )

    @staticmethod
    def _balance() -> float:
        try:
            from execution.live_state import _wallet_available_balance
            from exchange.client import ExchangeClient
            from app.services.active_wallet_service import (
                active_wallet_service,
            )

            payload = ExchangeClient().get_balances() or {}
            rows = (payload.get("result")
                    if isinstance(payload, dict) else payload)
            balance = _wallet_available_balance(rows or [])
            return float(active_wallet_service.effective_balance(balance))
        except Exception:  # noqa: BLE001
            return 0.0

    def _note(self, event: str, detail: dict) -> None:
        """One row in the live journal's append-only ledger, so 'why did
        the autopilot not trade' is answerable from the same file that
        answers 'what did it trade'."""
        try:
            from execution import live_journal

            live_journal.record_note(event, {"via": "live_autopilot",
                                              **detail})
        except Exception:  # noqa: BLE001 - a note must never raise
            pass


def _f(value):
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out


def _index_path():
    """Where the live ledger lives -- always `live_journal`'s own path.

    Was a second, independent computation of the same location
    (`PROJECT_ROOT / "data" / "live_trades" / "index.jsonl"`), which
    meant the stop rules read one file while every `_note()` wrote to
    another the moment either side moved. The test quarantine
    (tests/conftest.py) redirects `live_journal.INDEX_PATH` into a
    sandbox; with a hard-coded path here the stop rules kept reading
    the PRODUCTION ledger while the notes they were being judged
    against went to the temp one. One owner, one path.

    Still a function, not a constant: a test can still point it at a
    fixture ledger by redirecting `live_journal.INDEX_PATH`.
    """
    from execution.live_journal import INDEX_PATH

    return INDEX_PATH


live_autopilot_service = LiveAutopilotService()
