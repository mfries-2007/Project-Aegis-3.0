"""
Maker rest/replace loop on the demo account (Stage 1 of
docs/MAKER_ENTRY_EXPERIMENT.md).

The decision layer stamps every entry candidate with a `maker_entry`
verdict (decision/risk/maker_entry.py): MAKER_REST when the level is a
genuine pullback target, TAKER otherwise. This service executes the
MAKER_REST branch on the demo testnet — one rest per symbol:

- rest: post-only limit at the level via the risk-gated order manager
  (a crossed rest is exchange-rejected by construction);
- fill: the position poll (execution/demo_recorder) sees size > 0 on
  THIS rest's product — the rest filled, at the limit price, maker fee
  (a manual position on any other symbol is never a fill);
- take-if-crossed: while resting, if a fresh tick's price has moved a
  trigger distance AGAINST the rest (through the level), the move is
  real and running — cancel and enter taker, never watch it leave;
- timeout: MAKER_REST_TIMEOUT_CANDLES ticks without a fill -> the level
  is stale -> cancel, no chase.

Every state change lands in the fill-quality event file
(data/execution/maker_events.jsonl): REST_PLACED, REST_FILLED,
REST_CANCELLED_TIMEOUT, REST_CANCELLED_CROSSED, TAKER_FALLBACK —
the raw material for fill rate and adverse selection per strategy.

Safety: the rest exists only while the demo automation layer is armed
and enabled (is_active() — the same dual switch as market entries),
one rest per symbol, and every exception is contained — a maker
problem must never break analysis or the demo tick. Disabled by
default: the experiment runs only when AEGIS_MAKER_ENTRY=1, and a
disarmed layer cancels any live rest (REST_CANCELLED_DISARMED).
"""

import json
import logging
import os
import threading
import time
from datetime import datetime, timezone

from app.services.execution_safety_service import execution_safety_service
from config.instruments import normalize_price
from core.paths import DATA_DIR

MAKER_EVENTS_PATH = DATA_DIR / "execution" / "maker_events.jsonl"

# Take-if-crossed trigger: when price has moved this fraction of the
# entry-to-stop distance beyond the level, the level is being violated,
# not retested. Borrowed from the paper bed's spirit (Hummingbot's
# take-if-crossed) but expressed in R so it scales per strategy.
TAKE_IF_CROSSED_R = 0.25

# Ticks (analysis decisions) a rest may wait before it is stale.
MAKER_REST_TIMEOUT_TICKS = 12

# Operator schedule for the venue watch, in seconds. Unset or
# <= 0 means "do not watch": the watch signs a venue call on
# a timer, so it is an explicit opt-in, not a silent default.
RECONCILE_INTERVAL_ENV = "AEGIS_MAKER_RECONCILE_SECONDS"


class MakerRestService:
    """One resting post-only entry per symbol on the demo testnet."""

    def __init__(self):
        self._rests = {}
        self._lock = threading.Lock()
        self._restored = self._restore_from_journal()
        # Announce the flag state at construction. A feature switch you
        # cannot see from the outside is indistinguishable from one that
        # silently failed to apply -- and the whole point of this file
        # is that the maker path is measurably different from taker.
        logging.getLogger("root").info(
            "MAKER ENTRY: %s (AEGIS_MAKER_ENTRY=%s)",
            "ARMED - post-only entries, maker fee rate"
            if self.enabled() else "OFF - taker entries",
            os.environ.get("AEGIS_MAKER_ENTRY", "<unset>"),
        )

        # The venue watch: journal replay reconstructs from what WE
# sent, so the restart window is exactly when this process's
# belief and the venue's diverge. When the operator schedules an
# interval, a daemon thread asks the venue right after recovery
# and then periodically. It calls the same REPORT-ONLY reconcile()
# an operator could call, and exits on no_credentials so a
# keyless process pays nothing for the schedule it cannot use.
        self._reconcile_thread = None
        interval = self._reconcile_watch_interval()
        if interval:
            self._reconcile_thread = threading.Thread(
                target=self._reconcile_watch, args=(interval,),
                name="maker-reconcile-watch", daemon=True,
            )
            self._reconcile_thread.start()

    # -------------------------------------------------
    # Venue watch
    # -------------------------------------------------

    @staticmethod
    def _reconcile_watch_interval():
        """The operator's reconcile schedule: 0 means do not watch."""
        raw = os.environ.get(RECONCILE_INTERVAL_ENV, "").strip()
        try:
            interval = int(raw)
        except ValueError:
            return 0
        return interval if interval > 0 else 0

    def _reconcile_watch(self, interval):
        """Ask the venue immediately, then every `interval` seconds.

        Exits as soon as the credentials are absent -- a watch that
        cannot ask must not sit spinning. Every other outcome is
        reported and survived: the watch exists because downtime
        DIVERGES belief and venue, and a diverging world is exactly
        when the watch must not be the thing that dies.
        """
        while True:
            try:
                report = self.reconcile()
            except Exception as error:  # noqa: BLE001 - watch must not die
                logging.getLogger("root").error(
                    "[MAKER REST] reconcile watch iteration failed: %s",
                    error,
                )
                report = {"status": "error"}
            if report.get("status") == "no_credentials":
                logging.getLogger("root").info(
                    "[MAKER REST] reconcile watch exiting: no testnet "
                    "credentials in this process"
                )
                return
            time.sleep(interval)

    # -------------------------------------------------
    # Restart recovery
    # -------------------------------------------------

    def _restore_from_journal(self):
        """Re-adopt rests this process placed before it restarted.

        `_rests` is in-memory, so a restart used to forget every rest it
        had resting while the VENUE kept them live: nobody timed them
        out, nobody cancelled them when crossed, and a later fill landed
        for a position nothing in this process had opened. The journal
        is the record that survives, and an order whose last mention is
        a REST_PLACED may still be resting.

        Restoring into `_rests` is also what stops a duplicate:
        `_on_decision_locked` returns early when a rest exists for the
        symbol, so a recovered order is re-managed (timeout, crossed,
        filled) instead of being replaced by a second one.

        Returns the report so the caller can log it. A journal that
        could not be read yields nothing restored AND says so, because
        "no rests" and "we do not know what is resting" are different
        states and only one of them is safe to act on.
        """
        try:
            from execution.maker_state import restore_report

            report = restore_report(MAKER_EVENTS_PATH)
        except Exception as error:  # noqa: BLE001 - recovery must not block boot
            logging.getLogger("root").error(
                "[MAKER REST] journal replay failed; any rest still on "
                "the venue is now unmanaged: %s", error,
            )
            return {"live": [], "unreadable": 1, "path": str(MAKER_EVENTS_PATH),
                    "exists": MAKER_EVENTS_PATH.exists(), "rows": 0}

        for entry in report.get("live") or []:
            symbol = entry.get("symbol")
            if not symbol:
                continue
            self._rests[symbol] = {
                "symbol": symbol,
                "side": entry.get("side"),
                "limit_price": entry.get("limit_price"),
                "order_id": entry.get("order_id"),
                "strategy": entry.get("strategy"),
                "product_id": self._product_id(symbol),
                # A recovered rest has not been ticking in this process.
                # Starting at zero gives it a full timeout budget rather
                # than cancelling it on the first decision, which would
                # turn recovery into a churn loop.
                "ticks_waited": 0,
                "opened_at": entry.get("opened_at") or datetime.now(
                    timezone.utc
                ).isoformat(timespec="seconds"),
                "recovered": True,
            }

        live = report.get("live") or []
        if live or report.get("unreadable"):
            logging.getLogger("root").warning(
                "[MAKER REST] recovered %d rest(s) from %s "
                "(unreadable rows: %d): %s",
                len(live), report.get("path"), report.get("unreadable", 0),
                ", ".join(
                    f"{e.get('symbol')}#{e.get('order_id')}" for e in live
                ) or "-",
            )
        return report

    # -------------------------------------------------
    # Feature switch
    # -------------------------------------------------

    @staticmethod
    def enabled():
        """The experiment runs only when explicitly switched on."""
        return os.environ.get("AEGIS_MAKER_ENTRY", "0") == "1"

    # -------------------------------------------------
    # The hook, called from the demo tick
    # -------------------------------------------------

    def on_decision(self, decision):
        """Drive the rest lifecycle for one analysis decision.

        Order matters: fill/cancel checks run for existing rests first
        (they must see this tick's price before a new rest replaces
        them), then the new candidate may rest. Exception-safe: any
        failure returns a note, never raises into the demo tick.
        """
        if not self.enabled():
            return None
        symbol = str(decision.get("symbol") or "").upper()
        if not symbol:
            return None
        with self._lock:
            try:
                return self._on_decision_locked(decision, symbol)
            except Exception as error:  # noqa: BLE001 - never break the tick
                print("[MAKER REST]", error)
                return {"status": "error", "reason": str(error)}

    def _on_decision_locked(self, decision, symbol):
        # Safety: the rest exists only while the demo automation layer
        # is armed AND enabled (same dual gate as market entries). A
        # disarmed layer must not spin rests into timeouts.
        if not self._demo_automation_active():
            self._drop_all("demo automation not active")
            return None

        # 1) Lifecycle for an existing rest on this symbol.
        rest = self._rests.get(symbol)
        if rest is not None:
            price = _price(decision) or rest["limit_price"]
            outcome = self._check_rest(symbol, rest, decision, price)
            if outcome is not None:
                return outcome
            # Still resting: a new candidate never replaces an active
            # rest (one per symbol — replace would churn orders).
            return None

        # 2) A new candidate may rest (only when nothing is open).
        verdict = decision.get("maker_entry") or {}
        if verdict.get("action") != "MAKER_REST":
            return None
        if not decision.get("execution_ready"):
            return None
        if self._position_open(symbol):
            return {"status": "skipped", "reason": "position open"}

        self._place_rest(decision, symbol, verdict)
        return {"status": "resting", "symbol": symbol}

    # -------------------------------------------------
    # Lifecycle steps
    # -------------------------------------------------

    def _check_rest(self, symbol, rest, decision, price):
        """Fill / crossed / timeout checks. Returns a terminal note or
        None to continue resting."""
        rest["ticks_waited"] += 1

        if self._position_open(rest.get("product_id")):
            del self._rests[symbol]
            self._record(
                {
                    "event": "REST_FILLED",
                    "symbol": symbol,
                    "side": rest["side"],
                    "limit_price": rest["limit_price"],
                    "ticks_waited": rest["ticks_waited"],
                    "strategy": rest["strategy"],
                    "order_id": rest.get("order_id"),
                    "intended_entry_price": rest["limit_price"],
                    "fill_price": self._fill_price(
                        rest.get("product_id"), rest["limit_price"]
                    ),
                    "stop_loss": rest.get("stop_loss"),
                    "take_profit": rest.get("take_profit"),
                    "opened_at": rest.get("opened_at"),
                    "rest_seconds": self._rest_seconds(rest),
                    "filled_by": rest.get("product_id"),
                }
            )
            # The filled position belongs to the demo recorder from
            # here (register_entry happened at rest time? no — at
            # rest time there is no position; the recorder's poll
            # adopts tracked products only, so register on fill).
            self._register_fill(symbol, rest)
            return {"status": "filled", "symbol": symbol}

        stop = float(rest.get("stop_loss") or 0)
        risk_per_unit = abs(float(rest["limit_price"]) - stop)
        crossed = False
        if risk_per_unit > 0:
            if rest["side"] == "BUY":
                crossed = price <= rest["limit_price"] - (
                    TAKE_IF_CROSSED_R * risk_per_unit
                )
            else:
                crossed = price >= rest["limit_price"] + (
                    TAKE_IF_CROSSED_R * risk_per_unit
                )

        if crossed:
            del self._rests[symbol]
            self._cancel_order(symbol, rest)
            self._record(
                {
                    "event": "REST_CANCELLED_CROSSED",
                    "symbol": symbol,
                    "side": rest["side"],
                    "limit_price": rest["limit_price"],
                    "price": price,
                    "strategy": rest["strategy"],
                    "order_id": rest.get("order_id"),
                    "stop_loss": rest.get("stop_loss"),
                    "take_profit": rest.get("take_profit"),
                    "opened_at": rest.get("opened_at"),
                    "rest_seconds": self._rest_seconds(rest),
                }
            )
            self._record(
                {
                    "event": "TAKER_FALLBACK",
                    "symbol": symbol,
                    "side": rest["side"],
                    "price": price,
                    "strategy": rest["strategy"],
                    "order_id": rest.get("order_id"),
                    "stop_loss": rest.get("stop_loss"),
                    "take_profit": rest.get("take_profit"),
                    "opened_at": rest.get("opened_at"),
                    "rest_seconds": self._rest_seconds(rest),
                    "reason": "level violated; take-if-crossed",
                }
            )
            return {
                "status": "crossed",
                "symbol": symbol,
                "action": "taker_fallback",
            }

        if rest["ticks_waited"] >= MAKER_REST_TIMEOUT_TICKS:
            del self._rests[symbol]
            self._cancel_order(symbol, rest)
            self._record(
                {
                    "event": "REST_CANCELLED_TIMEOUT",
                    "symbol": symbol,
                    "side": rest["side"],
                    "limit_price": rest["limit_price"],
                    "ticks_waited": rest["ticks_waited"],
                    "strategy": rest["strategy"],
                    "order_id": rest.get("order_id"),
                }
            )
            self._record(
                {
                    "event": "MISSED_OPPORTUNITY",
                    "symbol": symbol,
                    "side": rest["side"],
                    "limit_price": rest["limit_price"],
                    "ticks_waited": rest["ticks_waited"],
                    "strategy": rest["strategy"],
                    "order_id": rest.get("order_id"),
                    "stop_loss": rest.get("stop_loss"),
                    "take_profit": rest.get("take_profit"),
                    "opened_at": rest.get("opened_at"),
                    "rest_seconds": self._rest_seconds(rest),
                }
            )
            return {"status": "timeout", "symbol": symbol}

        return None

    def _place_rest(self, decision, symbol, verdict):
        manager = self._get_manager()
        # The rest level is a CHOICE derived from structure, so it can
        # land between ticks and the venue would reject it at placement --
        # turning a computed rest into a silent missed entry. Snap to the
        # symbol's grid here, the one place a computed price is meant to be
        # adjusted; order_manager's fail-closed tick check stays the
        # backstop for anything that still arrives off-grid.
        limit_price = normalize_price(symbol, float(verdict["limit_price"]))
        side = str(decision.get("side") or "").upper()
        entry = float(
            decision.get("entry") or limit_price
        )
        stop_loss = float(decision.get("stop_loss") or 0)
        if stop_loss <= 0:
            raise RuntimeError("rest refused: decision lacks stop_loss")
        result = manager.place_limit_order(
            symbol,
            side,
            1,
            limit_price,
            entry=entry,
            stop_loss=stop_loss,
            risk_per_trade_pct=0.01,
            post_only=True,
            context={
                "automation": "demo_maker_rest",
                "strategy": decision.get("strategy"),
            },
        )
        from datetime import datetime, timezone

        self._rests[symbol] = {
            "side": side,
            "limit_price": limit_price,
            "stop_loss": stop_loss,
            "take_profit": float(decision.get("take_profit") or 0),
            "strategy": decision.get("strategy"),
            "order_id": result.get("order_id"),
            "product_id": self._product_id(symbol),
            "ticks_waited": 0,
            "opened_at": datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            ),
        }
        self._record(
            {
                "event": "REST_PLACED",
                "symbol": symbol,
                "side": side,
                "limit_price": limit_price,
                "order_id": result.get("order_id"),
                "strategy": decision.get("strategy"),
                "post_only": True,
            }
        )

    # -------------------------------------------------
    # Collab with the rest of the execution layer
    # -------------------------------------------------

    def _demo_automation_active(self):
        """True only when the demo automation layer is armed and the
        user has the DEMO toggle on — the same dual gate that gates
        market entries. Rests must not exist while the layer is off."""
        try:
            from app.services.demo_trading_service import (
                demo_trading_service,
            )

            from app.services.execution_safety_service import (
                execution_safety_service,
            )

            return (
                demo_trading_service.is_enabled()
                and execution_safety_service.is_armed()
            )
        except Exception:  # noqa: BLE001 - fail closed, never rest
            return False

    def _drop_all(self, reason):
        """Cancel and forget every rest (layer disarmed mid-rest)."""
        for symbol, rest in list(self._rests.items()):
            del self._rests[symbol]
            self._cancel_order(symbol, rest)
            self._record(
                {
                    "event": "REST_CANCELLED_DISARMED",
                    "symbol": symbol,
                    "side": rest["side"],
                    "limit_price": rest["limit_price"],
                    "strategy": rest["strategy"],
                    "order_id": rest.get("order_id"),
                    "reason": reason,
                }
            )

    def _get_manager(self):
        from execution.order_manager import OrderManager

        return OrderManager(execution_safety_service._safety)

    def _position_open(self, product_id):
        """Fill detection: size > 0 on THIS rest's product only.

        The demo recorder polls the exchange every tick, so this reads
        the freshest size without a second signed call. Scoping to the
        rest's own product is the point: the recorder also adopts the
        user's manual positions (origin=MANUAL), and a manual position
        on any other symbol must never be mistaken for this rest's
        fill."""
        if product_id is None:
            return False
        try:
            from execution.demo_recorder import demo_recorder

            state = demo_recorder.tracked_products().get(
                int(product_id)
            )
            return bool(state) and float(state.get("lots") or 0) > 0
        except Exception:  # noqa: BLE001
            return False

    def _register_fill(self, symbol, rest):
        """Hand the filled position to the recorder so its close lands
        in the learning feed with the intended price intact."""
        try:
            from execution.demo_recorder import demo_recorder

            demo_recorder.register_entry(
                rest["product_id"],
                symbol,
                rest["side"],
                1,
                entry_price=rest["limit_price"],
                strategy=rest["strategy"],
            )
        except Exception as error:  # noqa: BLE001
            print("[MAKER REST] recorder register failed:", error)

    @staticmethod
    def _fill_price(product_id, fallback):
        """The recorder's adopted entry for the filled position, when
        available; else the limit. fill_price vs intended_entry_price
        is the trial's realized-slippage column."""
        try:
            from execution.demo_recorder import demo_recorder

            tracked = demo_recorder.tracked_products().get(product_id) or {}
            price = float(tracked.get("entry_price") or 0)
            return price if price > 0 else fallback
        except Exception:  # noqa: BLE001 - advisory field only
            return fallback

    @staticmethod
    def _rest_seconds(rest):
        """Wall-clock seconds the rest has been live (opened_at -> now).

        Stage 1's timeout counts TICKS (cadence = whatever drives the
        demo loop), Stage 0's counts 1m bars — tick counts are not
        comparable across stages, seconds are. Every terminal event
        records this so the trial's fill-rate denominators can be
        normalized later.
        """
        try:
            from datetime import datetime, timezone

            opened = datetime.fromisoformat(rest["opened_at"])
            return round(
                (
                    datetime.now(timezone.utc) - opened
                ).total_seconds(),
                1,
            )
        except (KeyError, TypeError, ValueError):
            return None

    def _product_id(self, symbol):
        from execution.order_manager import resolve_product_ids

        return (resolve_product_ids("testnet") or {}).get(symbol)

    def _cancel_order(self, symbol, rest):
        try:
            manager = self._get_manager()
            manager.cancel_order(symbol, rest.get("order_id"))
        except Exception as error:  # noqa: BLE001
            print("[MAKER REST] cancel failed:", error)

    # -------------------------------------------------
    # Records / introspection
    # -------------------------------------------------

    def _record(self, payload):
        try:
            MAKER_EVENTS_PATH.parent.mkdir(parents=True, exist_ok=True)
            row = {
                "at": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
                **payload,
            }
            from core.jsonl_append import append_jsonl

            append_jsonl(row, MAKER_EVENTS_PATH)
        except OSError as error:
            print("[MAKER REST] record failed:", error)

    def resting_state(self):
        with self._lock:
            return {k: dict(v) for k, v in self._rests.items()}

    # -------------------------------------------------
    # Venue reconciliation (the half replay cannot do)
    # -------------------------------------------------

    def reconcile(self):
        """Ask the venue which rests are ACTUALLY live, report, change nothing.

        Journal replay (`_restore_from_journal`) reconstructs from what
        WE sent, so it is blind to what happened while the process was
        down: a rest the venue filled or cancelled still replays as
        live, and an order placed by a process whose journal was lost is
        invisible to replay entirely. `reconcile_with_venue` asks the
        venue and reports the three differences that matter; this
        the venue watch (when scheduled) and any operator call are its
        production callers, scoped to what this service currently believes is resting.

        REPORT ONLY. Cancelling a vanished rest, or adopting a
        venue-only one, is a decision made with the whole picture in
        hand -- not a side effect of a status check.

        Credentials-gated: the testnet client needs DELTA_TESTNET_API_
        KEY/SECRET, so this raises before any network call when they
        are absent -- "cannot ask" must stay distinguishable from
        "asked and the venue is empty".
        """
        with self._lock:
            rests = [dict(rest) for rest in self._rests.values()]

        if not rests:
            # An empty replay set is a MEASUREMENT, not a shrug: the
            # venue still gets asked, so a divergence the journal
            # cannot see (a rest from a lost journal, or a manual
            # order) surfaces here as venue_only with the count
            # attached. On the watch's cadence this is the thing
            # that catches exactly what replay is blind to.
            report = {
                "status": "nothing_replayed",
                "reconciled": False,
                "reason": (
                    "no rests replayed from the journal; venue asked "
                    "anyway so a divergence the journal cannot see "
                    "still surfaces"
                ),
                "confirmed_live": None,
                "vanished": [],
                "venue_only": [],
                "venue_open_count": None,
            }
            try:
                from app.services.demo_trading_service import (
                    demo_trading_service,
                )

                client = demo_trading_service.testnet_client()
                if (
                    getattr(client, "api_key", "")
                    and getattr(client, "api_secret", "")
                ):
                    from execution.maker_state import (
                        reconcile_with_venue,
                    )

                    empty = reconcile_with_venue([], client)
                    report["venue_open_count"] = empty.get(
                        "venue_open_count"
                    )
                    report["venue_only"] = (
                        empty.get("venue_only") or []
                    )
                    report["unmatched_venue_rows"] = empty.get(
                        "unmatched_venue_rows"
                    )
                    if empty.get("reconciled"):
                        report["reconciled"] = True
                    if report["venue_open_count"]:
                        report["reason"] = (
                            "no rests replayed from the journal, but "
                            "the venue holds "
                            f"{report['venue_open_count']} open "
                            "order(s) replay cannot see -- this is the "
                            "divergence the watch exists to surface"
                        )
            except Exception as error:  # noqa: BLE001 - report must not die
                report["reason"] += f" (venue ask failed: {error})"
            try:
                self._record(
                    {
                        "event": "RECONCILE",
                        **{
                            k: v
                            for k, v in report.items()
                            if k != "confirmed_live"
                        },
                    }
                )
            except Exception as error:  # noqa: BLE001
                print("[MAKER REST] reconcile record failed:", error)
            return report

        from app.services.demo_trading_service import demo_trading_service

        client = demo_trading_service.testnet_client()
        if not (
            getattr(client, "api_key", "")
            and getattr(client, "api_secret", "")
        ):
            return {
                "status": "no_credentials",
                "reconciled": False,
                "reason": (
                    "DELTA_TESTNET_API_KEY/SECRET not set; the venue "
                    "cannot be asked. The replayed set is UNCHANGED."
                ),
                "confirmed_live": None,
                "vanished": [],
                "venue_only": [],
                "venue_open_count": None,
            }

        from execution.maker_state import reconcile_with_venue

        report = reconcile_with_venue(rests, client)
        report["status"] = (
            "reconciled" if report.get("reconciled") else "unresolved"
        )
        try:
            self._record({"event": "RECONCILE", **{
                k: v for k, v in report.items() if k != "confirmed_live"
            }})
        except Exception as error:  # noqa: BLE001 - report must not die
            print("[MAKER REST] reconcile record failed:", error)
        return report


def _price(decision):
    try:
        value = decision.get("price") or decision.get("last_price")
        return float(value) if value else None
    except (TypeError, ValueError):
        return None


maker_rest_service = MakerRestService()
