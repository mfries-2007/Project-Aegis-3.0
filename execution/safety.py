"""
Execution safety gate: arming, kill switch, and the audit trail.

An ExecutionSafety object must be armed in-process before any order is
built or sent, the environment must be selected via AEGIS_EXEC_ENV,
and the kill-switch file must be absent. Every decision is appended
to data/execution/audit.jsonl (one JSON object per line).

The kill switch is a plain file: data/execution/KILL_SWITCH. Create
it (even empty) to hard-stop all execution regardless of process or
environment. This keeps the control outside the codebase and obvious
to a human operator.
"""

import json
import os
from datetime import datetime, timezone

from core.paths import DATA_DIR

EXECUTION_DIR = DATA_DIR / "execution"
AUDIT_PATH = EXECUTION_DIR / "audit.jsonl"
KILL_SWITCH_PATH = EXECUTION_DIR / "KILL_SWITCH"

# Actions that take exposure OFF the book. The kill switch stops new risk
# and must never stop these -- see check_order_allowed.
CANCEL_ACTIONS = frozenset({"cancel_order", "cancel_all"})


class ExecutionBlocked(RuntimeError):
    """Raised when an order attempt fails a safety gate."""


def kill_switch_present():
    return KILL_SWITCH_PATH.exists()


def _audit(event):
    try:
        EXECUTION_DIR.mkdir(parents=True, exist_ok=True)
        entry = {
            "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            **event,
        }
        from core.jsonl_append import append_jsonl

        append_jsonl(entry, AUDIT_PATH)
    except OSError:
        # Audit failures must never crash the trading path, but a
        # missing audit trail is itself a Phase-12 review item.
        pass


def audit_path():
    return AUDIT_PATH


class ExecutionSafety:
    """
    Process-local arm/disarm state plus the pre-order gate.

    Arm requires AEGIS_EXEC_ARMED=1 in the environment AND an explicit
    call to arm(reason). Disarm() removes in-process arming
    immediately; the env var alone is never sufficient.
    """

    def __init__(self, component="execution"):
        self.component = component
        self._armed = False
        # Optional exchange-side cancel-on-disconnect (checklist 2.5).
        # Attached by the caller that owns a signed client; see
        # attach_deadman(). None means "no deadman" and arm()/disarm()
        # behave exactly as before.
        self._deadman = None

    def attach_deadman(self, deadman):
        """Attach an exchange-side DeadmanSwitch (checklist 2.5).

        When attached, arm() starts it and disarm() stops it, so real
        automation runs with exchange-side protection instead of
        relying on the manual rehearsal script alone. Omit it and
        arm()/disarm() are unchanged (the documented gap)."""
        self._deadman = deadman
        return deadman

    @property
    def armed(self):
        return self._armed

    def arm(self, reason=""):
        if os.environ.get("AEGIS_EXEC_ARMED", "").strip() != "1":
            _audit(
                {
                    "event": "ARM_REJECTED",
                    "component": self.component,
                    "reason": "AEGIS_EXEC_ARMED != 1",
                }
            )
            raise ExecutionBlocked(
                "Cannot arm: AEGIS_EXEC_ARMED=1 must be set in the "
                "environment before arm() is called."
            )
        self._armed = True
        _audit(
            {
                "event": "ARMED",
                "component": self.component,
                "reason": reason,
            }
        )
        # 2.5: start the exchange-side deadman if one is attached.
        # Fail CLOSED -- arming without the protection we explicitly
        # asked for is unsafe, so a deadman that cannot start blocks
        # the arm (and disarms).
        if self._deadman is not None:
            try:
                self._deadman.start()
            except Exception as error:  # noqa: BLE001
                self._armed = False
                _audit(
                    {
                        "event": "DEADMAN_START_FAILED",
                        "component": self.component,
                        "reason": str(error),
                    }
                )
                raise ExecutionBlocked(
                    f"deadman could not start; execution not armed: "
                    f"{error}"
                ) from error

    def disarm(self, reason=""):
        # 2.5: stop the deadman BEFORE disarming, so its ack thread is
        # joined before check_order_allowed would start refusing it.
        # Best-effort: a stop failure must never block disarm.
        if self._deadman is not None:
            try:
                self._deadman.stop()
            except Exception:  # noqa: BLE001
                pass
        self._armed = False
        _audit(
            {
                "event": "DISARMED",
                "component": self.component,
                "reason": reason,
            }
        )

    def check_order_allowed(self, action, context=None):
        """
        Raise ExecutionBlocked unless an order action may proceed.
        Returns the audit context dict on success.

        CANCELS are the one exemption from the kill-switch check. The
        switch stops new risk; pulling an order off the venue is the
        opposite, and the kill path itself needs it: the engage path
        touches the file BEFORE it sweeps
        (app/services/execution_safety_service._cancel_all_open_orders),
        so gating cancels on that file made the sweep structurally
        impossible. Measured 2026-10-16: engaging the switch left a live
        resting order on the venue while the engage note read "cancel-all
        sent for 0/6 symbol(s); FAILED 6: ... blocked (Kill switch
        present)". The layer must still be ARMED: this exempts the
        switch, not the arming rule.
        """
        context = dict(context or {})
        if kill_switch_present() and str(action) not in CANCEL_ACTIONS:
            _audit(
                {
                    "event": "BLOCKED_KILL_SWITCH",
                    "component": self.component,
                    "action": action,
                    **context,
                }
            )
            raise ExecutionBlocked(
                f"Kill switch present ({KILL_SWITCH_PATH}); "
                f"{action} blocked."
            )
        if kill_switch_present():
            # Allowed on purpose, and recorded as such: the audit trail
            # should say which action was let through while engaged and
            # why, not look like an ordinary ALLOWED.
            context["kill_switch"] = "present; cancel exempt"
        if not self._armed:
            _audit(
                {
                    "event": "BLOCKED_NOT_ARMED",
                    "component": self.component,
                    "action": action,
                    **context,
                }
            )
            raise ExecutionBlocked(
                f"{action} blocked: execution layer is not armed in "
                "this process (call arm() with AEGIS_EXEC_ARMED=1)."
            )
        _audit(
            {
                "event": "ALLOWED",
                "component": self.component,
                "action": action,
                **context,
            }
        )
        return context
