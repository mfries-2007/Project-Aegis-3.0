"""
App-facing execution-safety service (Step 6 of the readiness doc).

Responsibilities:
- Engage the kill switch: touch data/execution/KILL_SWITCH, then ask
  the execution layer's OrderManager to cancel every resting order.
  Trading-side code never imports this service; the disconnection
  regression test keeps it that way.
- Report kill-switch status for the toolbar indicator.
- Arm/disarm the execution layer in-process (each requires the user's
  AEGIS_EXEC_ARMED=1 env var; the app never sets it for you).

The kill switch must work even when the execution layer is unarmed:
touching the file is unconditional; cancel-all is attempted when
credentials and arming permit, and recorded either way.
"""

import logging

from execution.safety import ExecutionBlocked, ExecutionSafety, kill_switch_present

logger = logging.getLogger(__name__)

_KILL_SWITCH_NOTE = (
    "Kill switch is a plain file: data/execution/KILL_SWITCH. "
    "Present = every order attempt is refused. Delete the file to "
    "re-enable (after arming again if needed)."
)

# The provenance stamp for fills this service records. Paper has no
# exchange to charge it, so its commission is derived from the modelled
# rate rather than observed -- see realised_fee_capture below and
# learning/realised_fee_tier.py, which discards anything not stamped
# "exchange".
PAPER_PROVENANCE = "paper_engine"

# THE PER-TRADE RISK THE LIVE ORDER PATH SIZES WITH. One definition for
# both callers of place_manual_live_order - the human in the review
# dialog and the unattended autopilot (operator amendment 5b,
# 2026-10-29) - because a second literal in the autopilot would let its
# ticket and the gate disagree about how many lots were approved.
# 2% of the approved allocation; the risk engine refuses anything above
# 5% outright, and the aggregate caps and daily/loss-streak halts in
# risk/risk_engine.py are what bound the equity path.
LIVE_RISK_PER_TRADE_PCT = 0.02

# SMALL-ACCOUNT BAND (operator executive order 2026-10-30: "$2.80 is
# more than enough to open positions in all symbols at once with proper
# maximum required leverage").
#
# At the flat 2% the approved $2.80 funds a budget of $0.056, and one
# ETHUSD lot (0.01 ETH) risks $0.067 at a 0.30% stop and $0.30 at a
# 1.35% stop -- so sizing floored to 0 lots and the live path could
# never open ETH (or DOGE SWING at wide stops) however good the signal
# was. Leverage is what makes the MARGIN affordable (measured
# 2026-10-30: 4-21% of balance at the liquidation-clamped leverage);
# the RISK budget is a separate wall, and this band closes it.
#
# 5% is the risk engine's own hard ceiling -- calculate_position_size
# refuses anything above it as "not a defensible per-trade risk" -- so
# this widens live sizing to exactly the limit that engine already
# defends: $0.14 per trade at the approved $2.80, still bounded by the
# daily-drawdown and loss-streak halts in risk/risk_engine.py.
LIVE_RISK_PER_TRADE_PCT_SMALL_ACCOUNT = 0.05
SMALL_ACCOUNT_BALANCE_CEILING = 10.0


def live_risk_per_trade_pct(balance) -> float:
    """The risk percent this order path sizes with, for this balance.

    ONE definition, read by both callers of place_manual_live_order (the
    human review dialog and the unattended autopilot) and by the gate
    ceiling below, so the ticket, the sizing estimate and the gate's own
    max_risk_per_trade check can never disagree about the band.
    """
    try:
        balance = float(balance)
    except (TypeError, ValueError):
        return LIVE_RISK_PER_TRADE_PCT
    if 0 < balance < SMALL_ACCOUNT_BALANCE_CEILING:
        return LIVE_RISK_PER_TRADE_PCT_SMALL_ACCOUNT
    return LIVE_RISK_PER_TRADE_PCT


class ExecutionSafetyService:
    """Owns the app's view of the execution layer's safety controls."""

    def __init__(self):
        self._safety = ExecutionSafety(component="app")
        self._manager = None
        self._last_engage_note = ""

    # -------------------------------------------------
    # Kill switch
    # -------------------------------------------------

    def engage_kill_switch(self, reason="user action"):
        """
        Hard stop: touch the kill-switch file, then cancel all resting
        orders via the execution layer. Never raises; returns a
        human-readable note of exactly what happened.
        """
        import execution.safety as safety_module

        try:
            path = safety_module.KILL_SWITCH_PATH
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("", encoding="utf-8")
        except OSError as error:
            return f"KILL SWITCH FAILED TO WRITE FILE: {error}"

        canceled = "cancel-all not attempted (execution layer not armed)"
        if self._safety.armed:
            try:
                manager = self._get_manager()
                canceled = self._cancel_all_open_orders(manager)
            except ExecutionBlocked as error:
                canceled = f"cancel-all blocked: {error}"
            except Exception as error:  # noqa: BLE001
                canceled = f"cancel-all failed: {error}"

        import execution.safety as safety_module

        self._last_engage_note = (
            f"Kill switch ENGAGED ({reason}). {canceled}. {_KILL_SWITCH_NOTE}"
        )
        return self._last_engage_note

    def _cancel_all_open_orders(self, manager):
        """Cancel resting orders for EVERY mapped product.

        This used to call `manager.cancel_all()` with no arguments, but
        that signature requires a symbol: `cancel_all(self, symbol,
        context=None)`. The call raised TypeError, which the surrounding
        except turned into "cancel-all failed: ..." in the engage note --
        so engaging the kill switch blocked new orders while leaving
        every resting order live on the venue, and the note still read
        as though the sweep had been sent.

        Symbols come from resolve_product_ids, the same mapping
        `_product_id` resolves against, so this cannot drift from what
        the order path can actually trade.

        THE SWEEP DOES NOT END HERE. Measured on the venue 2026-10-16:
        `cancel_all(symbol)` answers {"success": true, "result": {}} and
        cancels NOTHING, so this first pass is a request that may or may
        not do anything. `_cancel_remaining_by_id` finishes the job.
        """
        from execution.order_manager import resolve_product_ids

        symbols = sorted(resolve_product_ids(self._manager_env(manager)))
        if not symbols:
            return (
                "no product ids resolved: RESTING ORDERS MAY STILL BE "
                "LIVE (block new orders, but nothing was cancelled)"
            )

        sent, failed = [], []
        for symbol in symbols:
            try:
                manager.cancel_all(symbol)
                sent.append(symbol)
            except ExecutionBlocked as error:
                failed.append(f"{symbol}: blocked ({error})")
            except Exception as error:  # noqa: BLE001 - one symbol must
                # not stop the rest of the sweep.
                failed.append(f"{symbol}: {error}")

        note = f"cancel-all sent for {len(sent)}/{len(symbols)} symbol(s)"
        if failed:
            note += f"; FAILED {len(failed)}: " + "; ".join(failed[:5])
        return note + ". " + self._cancel_remaining_by_id(manager)

    def _cancel_remaining_by_id(self, manager):
        """Second pass: cancel what the venue STILL reports open, by id.

        MEASURED 2026-10-16, against the venue: `cancel_all(symbol)` --
        DELETE /v2/orders/all with {"product_id": ...} -- answered
        {"success": true, "result": {}} and cancelled nothing. A resting
        XRPUSD order was still open afterwards, while the engage note
        read as though the sweep had been sent. `cancel_order(symbol,
        id)` DOES cancel: the venue returned state "cancelled" and its
        open list was empty after.

        So the sweep enumerates and cancels one by one, then RE-READS.
        A panic control's evidence is what the venue says afterwards,
        not what was sent.
        """
        client = getattr(manager, "client", None)
        if client is None:
            return "could not verify: no venue client on the manager"

        def open_orders():
            payload = client.get("/v2/orders",
                                 params={"state": "open"}) or {}
            return [
                (order.get("product_symbol") or order.get("symbol"),
                 order.get("id"))
                for order in (payload.get("result") or [])
            ]

        try:
            remaining = open_orders()
        except Exception as error:  # noqa: BLE001 - report, never raise
            return f"could not verify: {error}"
        if not remaining:
            return "venue reports 0 open orders"

        cancelled, failed = 0, []
        for symbol, order_id in remaining:
            try:
                manager.cancel_order(symbol, order_id)
                cancelled += 1
            except Exception as error:  # noqa: BLE001 - one order must
                # not stop the rest of the sweep.
                failed.append(f"{symbol}#{order_id}: {error}")

        try:
            left = len(open_orders())
        except Exception as error:  # noqa: BLE001
            return (f"cancelled {cancelled}/{len(remaining)} still-open "
                    f"order(s) by id; could not re-read: {error}")

        note = (f"cancelled {cancelled}/{len(remaining)} still-open "
                f"order(s) by id; venue now reports {left} open")
        if left:
            note += "; ORDERS MAY STILL BE LIVE"
        if failed:
            note += f"; FAILED {len(failed)}: " + "; ".join(failed[:3])
        return note

    @staticmethod
    def _manager_env(manager):
        environment = getattr(manager, "environment", None)
        return getattr(environment, "env", None)

    def is_engaged(self):
        try:
            return kill_switch_present()
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def kill_switch_path():
        """Read-only path of the kill-switch file, for status displays."""
        import execution.safety as safety_module

        return safety_module.KILL_SWITCH_PATH

    @staticmethod
    def event_journal_status():
        """Read-only integrity check of the execution event journal.

        Routes through execution.event_journal so app/ trade-path code
        (e.g. the Phase-11 status report) never imports the execution
        layer directly -- keeps the Phase-12 disconnection guard green.
        Returns {"events", "ok", "first_break", ...}; never raises.
        """
        try:
            from execution.event_journal import verify_chain

            return verify_chain()
        except Exception as error:  # noqa: BLE001 - status must not raise
            return {"events": 0, "ok": False, "first_break": None,
                    "error": str(error)}

    def status_note(self):
        if self.is_engaged():
            return self._last_engage_note or _KILL_SWITCH_NOTE
        return ""

    # -------------------------------------------------
    # Arming (in-process arm state only)
    # -------------------------------------------------

    def try_arm(self, reason="user action", *, startup_sweep=False):
        """Arm in-process. Requires AEGIS_EXEC_ARMED=1 set by the user.

        ``startup_sweep=True`` (the autostart/relaunch path) additionally
        runs the Phase-12 Step-C recovery sweep: remove resting orders a
        DEAD process left behind, before this one starts managing orders.
        The exchange deadman is the redundant layer -- measured 2026-10-28
        to NOT fire within 2h of ack starvation (see execution/deadman.py),
        so this sweep is the control that carries the gate's property on
        the unattended relaunch path. Off by default: tests and a manual
        toolbar arm must not touch venue orders as a side effect.
        """
        try:
            self._safety.arm(reason)
        except ExecutionBlocked as error:
            return False, str(error)
        note = "Execution layer ARMED in-process."
        if startup_sweep:
            note += self._startup_recovery_sweep()
        return True, note

    def _startup_recovery_sweep(self):
        """Cancel resting orders no live process here manages.

        Returns a note fragment; never raises -- a failed sweep must be
        SEEN (the note says so) without preventing the arm itself, because
        refusing to arm would leave the orphans exactly as open while also
        blocking the session. Journaled/undated/foreign orders are never
        touched (execution/recovery_sweep.py documents the guards).
        """
        try:
            from execution.recovery_sweep import sweep_startup_orphans
        except Exception as error:  # noqa: BLE001
            return f" Startup sweep unavailable: {error}."
        try:
            manager = self._get_manager()
            report = sweep_startup_orphans(manager.client, self._safety)
        except ExecutionBlocked as error:
            return f" Startup sweep blocked: {error}."
        except Exception as error:  # noqa: BLE001 - arm must not die here
            return (
                " Startup sweep FAILED -- resting orphans may still be "
                f"live: {error}."
            )
        status = report.get("status")
        if status == "ok":
            parts = [
                f" Startup sweep: {len(report.get('cancelled') or [])} "
                "orphan order(s) cancelled"
            ]
            still = report.get("still_open") or []
            if still:
                parts.append(
                    f"{len(still)} STILL OPEN -- investigate before "
                    "trading"
                )
            return "; ".join(parts) + "."
        if status == "not_established":
            return (
                " Startup sweep NOT ESTABLISHED (orphans may remain): "
                f"{report.get('reason')}."
            )
        return f" Startup sweep: {status}."

    def disarm(self, reason="user action"):
        self._safety.disarm(reason)
        return "Execution layer disarmed in-process."

    def is_armed(self):
        return self._safety.armed

    # -------------------------------------------------
    # Realised-fee journal (the sanctioned path)
    # -------------------------------------------------

    def realised_fee_capture(self, **fill):
        """Append one realised-fee leg to the measurement journal.

        THE SANCTIONED PATH. The Phase 12 guard
        (tests/test_execution_safety.py) forbids any module under
        app/services/ except this file, demo_trading_service.py and
        maker_rest_service.py from importing execution/. Paper trading
        needs to record what its fills actually cost -- that is the
        input to the measured fee tier, and without it the tier can
        only ever be an assumption -- but it may not reach into the
        execution layer to do it.

        So the writer lives here, in one of the three sanctioned
        owners, and paper_trading_service asks this service for the
        callable rather than importing execution/ itself. Same pattern
        as `_get_manager` below and the demo service's
        `testnet_client()`.

        UNIT CONVERSION happens here, once. Paper trading reports size
        in BASE UNITS; execution/realised_fees.py computes notional as
        price x size x lot_size because venue fills report size in
        CONTRACTS. Feeding base units straight in divides BTC notional
        by 1000 and inflates the measured fee rate exactly 1000x --
        which is what produced the bogus "24x the modelled rate"
        reading config/instruments.py warns about at import.

        WHY THE EXCEPT BELOW LOGS (2026-10-05)
        --------------------------------------
        "Never break a trade" is the right rule here and it is kept:
        the call still returns None rather than propagating. But a
        SILENT one is not the same contract. This body used to swallow
        every exception with a bare `except Exception: return None`,
        and the consequence is now worth recording: when
        `realised_fees.capture` gained a `provenance` parameter, this
        call site kept passing it and raised TypeError -- which the bare
        except destroyed. The advisory fee feed died, no row was ever
        written, and the tests that guard it failed with
        `KeyError: 'fills'`, i.e. "capture was never called". That is
        actively misleading: capture WAS called, it raised, and the
        journal simply stopped growing with nothing anywhere saying so.

        So the failure is logged. The measured fee tier is derived from
        this journal, and a feed that dies quietly is how a tier starts
        disagreeing with the exchange with no evidence of when it
        stopped being true.
        """
        try:
            from execution import realised_fees

            leg = str(fill.pop("leg", None) or fill.get("role") or "fill")
            lot = fill.get("lot_size")
            # Provenance is stamped HERE, by the sanctioned writer, rather
            # than left to each caller to remember.
            #
            # This file is one of only three allowed to reach the
            # execution layer, and paper trading is the only thing that
            # calls realised_fee_capture. A paper fill's commission was
            # DERIVED from the modelled fee rate, so its ratio to the
            # model is 1.0 by construction -- admitting those rows into
            # the measured tier could only ever reproduce the
            # assumption. learning/realised_fee_tier.py already discards
            # anything whose provenance is not "exchange", so an
            # unstamped paper row is both counted as evidence and
            # indistinguishable from a caller who simply forgot.
            #
            # setdefault, not overwrite: a caller that genuinely has a
            # venue fill keeps its own stamp.
            fill.setdefault("provenance", PAPER_PROVENANCE)
            provenance = fill.get("provenance")
            row = dict(fill, id=fill.get("position_id"))
            try:
                size = float(row.get("size"))
                lot_value = float(lot)
                if size and lot_value > 0:
                    row["size"] = size / lot_value
            except (TypeError, ValueError):
                pass
            return realised_fees.capture(
                [row], fill.get("symbol"), lot, leg,
                # capture() writes the provenance into the journal row,
                # so passing it only inside the fill payload would be
                # dropped by the very function that writes the record.
                provenance=provenance,
            )
        except Exception as error:  # noqa: BLE001 - never break a trade
            # Still swallowed -- a fill that already happened must not be
            # failed by a broken measurement path -- but LOUD, because
            # this journal is the input to the measured fee tier and a
            # dead advisory feed is otherwise indistinguishable from a
            # quiet one.
            logger.warning(
                "realised fee capture FAILED for %s leg=%s: %s: %s -- "
                "no row was appended to the realised-fee journal, so the "
                "measured fee tier is now missing this fill",
                fill.get("symbol"), fill.get("leg"),
                type(error).__name__, error,
                exc_info=True,
            )
            return None

    # -------------------------------------------------
    # Order manager (lazy; env resolution may fail)
    # -------------------------------------------------

    def _get_manager(self):
        if self._manager is None:
            from execution.order_manager import OrderManager

            self._manager = OrderManager(self._safety)
        return self._manager

    def live_order_scope(self, symbol, trade_mode, strategy):
        """Read whether a candidate belongs to the current live pilot scope."""
        from execution.live_scope import scope_permits

        return scope_permits(symbol, trade_mode, strategy)

    def live_order_phrase(self, ticket):
        """Build the per-order confirmation phrase for a displayed ticket."""
        from execution.live_scope import ticket_phrase

        return ticket_phrase(
            ticket["symbol"], ticket["side"], ticket["lots"],
            ticket["entry"], ticket["stop_loss"], ticket["take_profit"],
        )

    def live_order_price_precision(self, symbol):
        """Venue precision for a live ticket, exposed outside execution/."""
        from execution.live_scope import price_precision

        return price_precision(symbol)

    def live_order_lots(self, symbol, entry, stop_loss):
        """Risk-derived lots for a ticket, using the SAME arithmetic
        ``place_manual_live_order`` will enforce.

        The autopilot has to know the lot count BEFORE it builds the
        ticket, because the confirmation phrase embeds it. Duplicating
        the balance read here would let the two drift, so this asks
        ``risk.risk_engine.calculate_position_size`` -- the exact
        function the risk gate calls -- with the same balance the gate
        is given (the approved allocation) and the same 2% risk the
        order path passes.

        Returns 0 when nothing sizes. The gate still refuses an
        oversize request afterwards, so an estimate that is too HIGH
        is caught and one that is too LOW just trades smaller: this is
        fail-closed in both directions.
        """
        import math

        from execution.live_state import _wallet_available_balance
        from exchange.client import ExchangeClient
        from risk.risk_engine import RiskViolation, calculate_position_size

        try:
            entry = float(entry)
            stop_loss = float(stop_loss)
        except (TypeError, ValueError):
            return 0
        if not (math.isfinite(entry) and math.isfinite(stop_loss)):
            return 0
        if entry <= 0 or stop_loss <= 0 or entry == stop_loss:
            return 0

        payload = ExchangeClient().get_balances() or {}
        rows = (
            payload.get("result")
            if isinstance(payload, dict)
            else payload
        )
        balance = _wallet_available_balance(rows or [])
        if balance <= 0:
            return 0
        from app.services.active_wallet_service import active_wallet_service

        approved = float(active_wallet_service.effective_balance(balance))
        if not math.isfinite(approved) or approved <= 0:
            return 0

        # RISK_PER_TRADE_PCT is the number place_manual_live_order
        # passes to the gate. One definition, one place: a second
        # literal here is how the ticket and the gate start disagreeing
        # about how many lots the operator just approved.
        try:
            size = calculate_position_size(
                approved, live_risk_per_trade_pct(approved), entry, stop_loss, symbol
            )
        except RiskViolation:
            return 0
        lots = int(size.get("lots") or 0)
        from config.exec_policy import LIVE_MAX_OPEN_LOTS

        return max(0, min(lots, LIVE_MAX_OPEN_LOTS))

    def place_manual_live_order(
        self,
        ticket,
        confirmation,
        *,
        quote_reader=None,
        via="terminal_manual_live_order",
    ):
        """Submit one explicitly confirmed live order with verified exits.

        The quote must remain within one venue tick of the reviewed entry.
        A market fill can still move after this preflight, so protective
        exits are attached immediately and a failed attachment triggers a
        reduce-only flatten attempt.
        """
        from decimal import Decimal
        import math

        from config.instruments import get_spec
        from execution.live_scope import LiveOpeningAuthorization
        from execution.live_state import (
            _wallet_available_balance,
            open_positions_reader,
        )
        from execution.risk_gate import RiskGate, RiskLimits
        from exchange.ticker_service import TickerService

        symbol = str(ticket.get("symbol") or "").strip().upper()
        side = str(ticket.get("side") or "").strip().upper()
        try:
            lots = int(ticket.get("lots") or 0)
            entry = float(ticket.get("entry") or 0)
            stop_loss = float(ticket.get("stop_loss") or 0)
            take_profit = float(ticket.get("take_profit") or 0)
        except (TypeError, ValueError) as error:
            raise ValueError("ticket contains invalid numeric fields") from error
        mode = str(ticket.get("trade_mode") or "").strip().upper()
        strategy = str(ticket.get("strategy") or "")

        # Opening-size ceiling (operator executive order 2026-10-29:
        # "10 lots at 100x is the cap"). This used to hard-require
        # exactly 1 lot, which made LIVE_MAX_OPEN_LOTS unreachable for
        # the manual path. The same constant now bounds it, so the risk
        # gate and this path cannot disagree about the cap.
        from config.exec_policy import LIVE_MAX_OPEN_LOTS

        if lots < 1 or lots > LIVE_MAX_OPEN_LOTS:
            raise ValueError(
                f"manual live orders accept 1..{LIVE_MAX_OPEN_LOTS} "
                f"lots; ticket asked for {lots}"
            )
        if (
            side not in ("BUY", "SELL")
            or not all(math.isfinite(value) and value > 0 for value in
                       (entry, stop_loss, take_profit))
        ):
            raise ValueError("ticket requires a valid side, entry, stop and target")
        if side == "BUY" and not stop_loss < entry < take_profit:
            raise ValueError("BUY ticket must satisfy stop < entry < target")
        if side == "SELL" and not take_profit < entry < stop_loss:
            raise ValueError("SELL ticket must satisfy target < entry < stop")
        authorization = LiveOpeningAuthorization.from_ticket(
            symbol=symbol,
            side=side,
            lots=lots,
            entry=entry,
            stop_loss=stop_loss,
            take_profit=take_profit,
            trade_mode=mode,
            strategy=strategy,
            confirmation=confirmation,
        )
        if not self.is_armed():
            raise ExecutionBlocked("Execution is not armed in this app session.")
        if self.is_engaged():
            raise ExecutionBlocked("The kill switch is engaged; live order refused.")

        manager = self._get_manager()
        if not manager.environment.is_live:
            raise ExecutionBlocked(
                "The app execution environment is not live; no real order was sent."
            )

        spec = get_spec(symbol)
        read_quote = quote_reader or TickerService().price
        quote = read_quote(symbol)
        try:
            quote = float(quote)
        except (TypeError, ValueError) as error:
            raise RuntimeError("Live quote unavailable; no order was sent.") from error
        if not math.isfinite(quote) or quote <= 0:
            raise RuntimeError("Live quote unavailable; no order was sent.")
        places = max(
            0,
            -Decimal(str(spec.tick_size)).normalize().as_tuple().exponent,
        )
        if abs(Decimal(str(quote)) - Decimal(str(entry))) > Decimal(
            str(spec.tick_size)
        ):
            raise ValueError(
                f"Live quote {quote:.{places}f} is more than one venue tick "
                f"from reviewed entry {entry:.{places}f}; review a fresh ticket."
            )

        client = manager.client
        wallet_payload = client.get_balances() or {}
        wallet_rows = (
            wallet_payload.get("result")
            if isinstance(wallet_payload, dict)
            else wallet_payload
        )
        balance = _wallet_available_balance(wallet_rows or [])
        if balance <= 0:
            raise RuntimeError("Live available balance is unavailable or zero.")
        from app.services.active_wallet_service import active_wallet_service

        approved_balance = float(active_wallet_service.effective_balance(balance))
        if (
            not math.isfinite(approved_balance)
            or approved_balance <= 0
            or approved_balance > balance
        ):
            raise RuntimeError(
                "Approved trading allocation is unavailable or invalid; "
                "no order was sent."
            )
        # Limits the micro-pilot actually runs under. The dataclass
        # defaults keep max_open_positions=1 (the demo/testnet rehearsal
        # cap, and what the unit tests pin); REAL money runs one position
        # per live symbol so XRP, DOGE and ETH can stand side by side on
        # the one approved allocation (operator order 2026-10-30), with
        # the small-account risk band above as the per-trade ceiling.
        from config.exec_policy import LIVE_SYMBOL_ALLOWLIST

        gate = RiskGate()
        # Assigned rather than passed to the constructor: the test seam
        # FakeGate() takes no arguments, and limits are a per-call fact
        # here (they depend on this order's balance) in any case.
        gate.limits = RiskLimits(
            max_risk_per_trade=live_risk_per_trade_pct(approved_balance),
            max_open_positions=len(LIVE_SYMBOL_ALLOWLIST),
        )
        gate.load_state_from_balance(lambda: approved_balance)
        gate.attach_position_source(open_positions_reader(client))
        if not gate.refresh_positions():
            raise RuntimeError(
                "Live positions could not be verified; no order was sent."
            )
        manager.attach_risk_gate(gate)

        entry_result = manager.place_market_order(
            symbol,
            side,
            lots,
            entry=entry,
            stop_loss=stop_loss,
            risk_per_trade_pct=live_risk_per_trade_pct(approved_balance),
            live_opening=authorization,
            context={"via": via, "strategy": strategy},
        )
        try:
            bracket = manager.attach_protective_exits(
                symbol,
                entry=entry,
                take_profit_price=take_profit,
                stop_loss_price=stop_loss,
                lots=lots,
                side=side,
                context={"via": via},
            )
            if not bracket.get("take_profit", {}).get("order_id") or not bracket.get(
                "stop_loss", {}
            ).get("order_id"):
                raise RuntimeError(
                    "Venue did not confirm both protective exit order IDs."
                )
        except Exception as bracket_error:
            try:
                flattened = manager.close_position_market(
                    symbol,
                    context={"via": via + "_bracket_failure"},
                )
            except Exception as flatten_error:
                raise RuntimeError(
                    "Protective exits failed and the flatten attempt also failed; "
                    f"close {symbol} immediately by hand. Bracket: {bracket_error}; "
                    f"flatten: {flatten_error}"
                ) from bracket_error
            raise RuntimeError(
                "Protective exits were not confirmed; a reduce-only flatten was "
                f"sent: {flattened}"
            ) from bracket_error

        from execution.event_journal import append_event

        audit_error = None
        try:
            append_event(
                "LIVE_MANUAL_ORDER_CONFIRMED",
                {
                    "via": via,
                    "symbol": symbol,
                    "side": side,
                    "lots": lots,
                    "entry": entry,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                    "strategy": strategy,
                    "trade_mode": mode,
                    "quote_at_submit": float(quote),
                    "approved_balance": approved_balance,
                    "entry_order_id": entry_result.get("order_id"),
                    "stop_order_id": bracket["stop_loss"].get("order_id"),
                    "take_profit_order_id": bracket["take_profit"].get("order_id"),
                },
            )
        except Exception as error:
            audit_error = str(error)
            logger.error(
                "live order succeeded but confirmation audit failed: %s",
                error,
                exc_info=True,
            )

        # The trade record (operator executive order 2026-10-29:
        # "note every trade properly and save it in a folder").
        # Attempted AFTER the order is already safe, and it never
        # raises: a journal problem must not undo or obscure a filled
        # order, and live_journal leaves its own trace in errors.log.
        journal_trade_id = None
        try:
            from execution.live_journal import record_open

            journal_trade_id = record_open(
                {
                    "symbol": symbol,
                    "side": side,
                    "lots": lots,
                    "entry": entry,
                    "stop_loss": stop_loss,
                    "take_profit": take_profit,
                    "trade_mode": mode,
                    "strategy": strategy,
                    "confirmation": confirmation,
                },
                {
                    "entry": entry_result,
                    "bracket": bracket,
                    "quote_at_submit": float(quote),
                    "balance_before": balance,
                    "approved_balance": approved_balance,
                },
            )
        except Exception as error:  # noqa: BLE001 - record, never raise
            logger.error(
                "live order succeeded but trade journal write failed: %s",
                error,
                exc_info=True,
            )
            audit_error = audit_error or f"journal: {error}"

        return {
            "entry": entry_result,
            "bracket": bracket,
            "quote_at_submit": float(quote),
            "balance_before": balance,
            "approved_balance": approved_balance,
            "audit_error": audit_error,
            "journal_trade_id": journal_trade_id,
        }

    def set_manager(self, manager):
        """Test seam."""
        self._manager = manager


execution_safety_service = ExecutionSafetyService()
