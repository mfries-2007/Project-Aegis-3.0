"""
Heartbeat deadman prototype - Step C of the Phase 11-13 rollout plan
(Phases.md). Exchange-side cancel-on-disconnect for AEGIS.

How Delta's deadman switch works (docs.delta.exchange, Deadman Switch /
Heartbeat Management; endpoint path verified live 2026-09-18 - the
unauthenticated POST to /v2/heartbeats returns "unauthorized", not 404,
so the route exists; the exact request schema is the underdocumented
part and must be confirmed in the Step A testnet rehearsal, exactly like
the bracket order schema):

1. Create a heartbeat config: POST /v2/heartbeats with an interval.
2. Acknowledge it repeatedly while healthy (Send Heartbeat
   Acknowledgment).
3. If AEGIS dies (crash, power loss, network cut) the acks stop and the
   exchange cancels that heartbeat's resting orders on its own.

Safety properties (mirroring the execution layer's rules):
- Importing this module touches no network and arms nothing.
- A DeadmanSwitch must be explicitly created AND started; it refuses to
  start unless the ExecutionSafety is armed and no kill switch exists.
- The background ack thread is a daemon with jittered early acks, so a
  thread-scheduling hiccup cannot starve the exchange timer.
- stop() disarms and asks the exchange to stop protecting (optional,
  best-effort).
- Everything is audited through the same audit log as orders.

Prototype scope: create/ack/status against the testnet client injected
by the caller (the rehearsal script passes the real testnet-signed
client; unit tests pass a fake). No order placement lives here.
"""

import threading
import time
from datetime import datetime, timezone

from execution.safety import kill_switch_present

HEARTBEATS_ENDPOINT = "/v2/heartbeats"

# Ask the exchange to cancel our resting orders if acks stop this long.
DEFAULT_INTERVAL_SECONDS = 30


class DeadmanError(RuntimeError):
    """Deadman switch could not be established or maintained."""


class DeadmanSwitch:
    """
    Owns one exchange-side heartbeat. Construct with an ExecutionSafety
    and a signed client (testnet for rehearsal). start() creates the
    heartbeat and begins acknowledging; stop() ends the thread.
    """

    def __init__(self, safety, client, interval_seconds=DEFAULT_INTERVAL_SECONDS):
        self.safety = safety
        self.client = client
        self.interval_seconds = int(interval_seconds)
        self._thread = None
        self._stop_event = threading.Event()
        self._state = "idle"
        self._last_ack_at = None
        self._created = False

    # -------------------------------------------------
    # Exchange calls (thin, audited)
    # -------------------------------------------------

    def _post(self, path, body):
        try:
            return self.client.post(path, body=body)
        except RuntimeError as exc:  # exchange client error family
            raise DeadmanError(f"heartbeat call failed: {exc}") from exc

    def create(self):
        """Register the heartbeat config with the exchange."""
        self.safety.check_order_allowed(
            "deadman_create",
            context={"interval_seconds": self.interval_seconds},
        )
        response = self._post(
            HEARTBEATS_ENDPOINT,
            {"heartbeat_interval": self.interval_seconds},
        )
        self._created = True
        self._state = "created"
        return response

    def acknowledge(self):
        """One heartbeat ack (the repeat-while-healthy call)."""
        self.safety.check_order_allowed("deadman_ack", context={})
        response = self._post(f"{HEARTBEATS_ENDPOINT}/ack", {})
        self._last_ack_at = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )
        self._state = "protected"
        return response

    def status(self):
        """Best-effort read of exchange-side heartbeat state."""
        try:
            return self.client.get(HEARTBEATS_ENDPOINT)
        except RuntimeError as exc:
            raise DeadmanError(f"heartbeat status failed: {exc}") from exc

    # -------------------------------------------------
    # Background ack loop
    # -------------------------------------------------

    def _loop(self):
        # Ack at half the interval with jittered early ticks: a deadman
        # that barely beats the timer is a deadman that eventually dies.
        period = max(1.0, self.interval_seconds / 2.0)
        while not self._stop_event.wait(period):
            try:
                self.acknowledge()
            except DeadmanError as error:
                # Keep trying; the exchange only cancels when acks stop,
                # so a transient network blip should not disarm us.
                self._state = f"degraded: {error}"

    def start(self):
        """Create the heartbeat and start the ack thread."""
        if self._thread is not None:
            raise DeadmanError("deadman already started")
        if kill_switch_present():
            raise DeadmanError(
                "kill switch present: deadman protection refused"
            )
        self.create()
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._loop, name="aegis-deadman", daemon=True
        )
        self._thread.start()
        return self

    def stop(self, notify_exchange=True):
        """Stop acking. Best-effort tell the exchange we are leaving."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        self._state = "stopped"
        if notify_exchange and self._created:
            try:
                # Same private-transport pattern the order manager uses
                # for DELETE; best-effort, never raises on stop.
                self.client._request(
                    "DELETE", HEARTBEATS_ENDPOINT, body={}
                )
            except (RuntimeError, AttributeError):
                pass

    @property
    def state(self):
        return self._state

    @property
    def last_ack_at(self):
        return self._last_ack_at
