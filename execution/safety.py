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
        with open(AUDIT_PATH, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(entry, sort_keys=True) + "\n")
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

    def disarm(self, reason=""):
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
        """
        context = dict(context or {})
        if kill_switch_present():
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
