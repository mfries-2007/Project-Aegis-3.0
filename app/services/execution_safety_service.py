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

    def try_arm(self, reason="user action"):
        """Arm in-process. Requires AEGIS_EXEC_ARMED=1 set by the user."""
        try:
            self._safety.arm(reason)
            return True, "Execution layer ARMED in-process."
        except ExecutionBlocked as error:
            return False, str(error)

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

    def set_manager(self, manager):
        """Test seam."""
        self._manager = manager


execution_safety_service = ExecutionSafetyService()
