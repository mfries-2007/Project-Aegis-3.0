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

import os

from execution.safety import ExecutionBlocked, ExecutionSafety, kill_switch_present

_KILL_SWITCH_NOTE = (
    "Kill switch is a plain file: data/execution/KILL_SWITCH. "
    "Present = every order attempt is refused. Delete the file to "
    "re-enable (after arming again if needed)."
)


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
                manager.cancel_all()
                canceled = "cancel-all sent for all mapped symbols"
            except ExecutionBlocked as error:
                canceled = f"cancel-all blocked: {error}"
            except Exception as error:  # noqa: BLE001
                canceled = f"cancel-all failed: {error}"

        import execution.safety as safety_module

        self._last_engage_note = (
            f"Kill switch ENGAGED ({reason}). {canceled}. {_KILL_SWITCH_NOTE}"
        )
        return self._last_engage_note

    def is_engaged(self):
        try:
            return kill_switch_present()
        except Exception:  # noqa: BLE001
            return False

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
        """
        try:
            from execution import realised_fees

            leg = str(fill.pop("leg", None) or fill.get("role") or "fill")
            lot = fill.get("lot_size")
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
            )
        except Exception:  # noqa: BLE001 - fee capture never breaks a trade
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
