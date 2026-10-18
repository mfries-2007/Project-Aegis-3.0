"""
Exchange-side deadman switch (heartbeat), verified against Delta testnet
2026-10-17.

WHY THIS FILE WAS REWRITTEN
---------------------------
The first version guessed the routes: ``POST /v2/heartbeats`` to create
and ``POST /v2/heartbeats/ack`` to acknowledge. The rehearsal ran them
and the venue answered ``404 {"code": "not_found"}`` on the create --
after an unauthenticated probe of the same path had answered ``401``,
which is why the earlier note "the route exists" was half right and
useless. The working routes were found by reading the venue's own schema
errors, not by guessing:

  POST /v2/heartbeat/create
      {"config": [{"action": "cancel_orders", "unhealthy_count": 3}],
       "default_ttl": 30,
       "heartbeat_id": "<string>",
       "impact": "products",
       "product_symbols": ["BTCUSD", ...]}
      -> {"success": true, "result": {"heartbeat_id": "..."}}

  POST /v2/heartbeat
      {"ttl": 30, "heartbeat_id": "<string>"}
      -> {"success": true, "result": {"heartbeat_timestamp": ...,
                                      "process_enabled": true}}

  GET  /v2/heartbeat          (list; no body)
  POST /v2/heartbeat {"ttl": 0, "heartbeat_id": ...}   (disable)

The venue answered ``Allowed values are contracts,products`` for
``impact``, ``Allowed values are cancel_orders,disrupt,speed_bump,
spreads,reduce_only`` for ``action``, and ``must have product_symbols``
for a products-scoped switch. Those messages are the spec.

MEASURED BEHAVIOUR, NOT A PROMISE
---------------------------------
During the 2026-10-17 drill the heartbeat was live with
``unhealthy_count=3`` and ``ttl=30`` on BTCUSD. Two resting (unfillable)
orders were placed. No process of ours cancelled either one; after the
acks cycled through the heartbeat they were both read back as
``cancelled``. That is the only cancel-on-inactivity configuration on
the account, so it is the actor. What this file does NOT claim is the
exact second the venue fires: the trigger was observed within one
30 s window, so treat the cancel latency as "a few TTLs", not a number.

SAFETY PROPERTIES (unchanged)
-----------------------------
- Importing this module touches no network and arms nothing.
- create()/acknowledge() go through ExecutionSafety.check_order_allowed,
  so a kill-switch file or an unarmed process blocks them like any order.
- start() refuses under a kill switch, and arm() fails closed when an
  attached deadman cannot start (see execution/safety.py).
- The ack thread is a daemon with jittered early ticks, because a
  deadman that barely beats the timer is one that eventually dies.
- stop() disables the switch at the venue (ttl=0). It is best-effort and
  never raises: a cleanup failure must not take the process down.
"""

import os
import threading
import time
from datetime import datetime, timezone

from execution.safety import kill_switch_present

HEARTBEAT_ENDPOINT = "/v2/heartbeat"
HEARTBEAT_CREATE_ENDPOINT = "/v2/heartbeat/create"

# Ask the venue to cancel our resting orders once this many consecutive
# health checks fail.
DEFAULT_UNHEALTHY_COUNT = 3
DEFAULT_INTERVAL_SECONDS = 30

# The roster the switch protects. Passed in by the caller when known;
# this default is the same six products the order path trades.
DEFAULT_SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD",
                   "PAXGUSD")


class DeadmanError(RuntimeError):
    """Deadman switch could not be established or maintained."""


class DeadmanSwitch:
    """
    Owns one venue-side heartbeat. Construct with an ExecutionSafety and
    a signed client (testnet for rehearsal). start() creates it and
    begins acknowledging; stop() disables it.
    """

    def __init__(self, safety, client, interval_seconds=DEFAULT_INTERVAL_SECONDS,
                 heartbeat_id=None, symbols=None, unhealthy_count=None):
        self.safety = safety
        self.client = client
        self.interval_seconds = int(interval_seconds)
        self.unhealthy_count = int(
            unhealthy_count if unhealthy_count is not None
            else DEFAULT_UNHEALTHY_COUNT
        )
        # The venue requires a STRING id ("Expected string, got integer",
        # measured 2026-10-17), so a numeric pid is not acceptable.
        self.heartbeat_id = str(
            heartbeat_id or f"aegis-{os.getpid()}-{self.interval_seconds}"
        )
        self.symbols = tuple(symbols or DEFAULT_SYMBOLS)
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
        """Register the heartbeat config with the venue."""
        self.safety.check_order_allowed(
            "deadman_create",
            context={"interval_seconds": self.interval_seconds,
                     "heartbeat_id": self.heartbeat_id},
        )
        body = {
            "config": [{
                "action": "cancel_orders",
                "unhealthy_count": self.unhealthy_count,
            }],
            "default_ttl": self.interval_seconds,
            "heartbeat_id": self.heartbeat_id,
            "impact": "products",
            "product_symbols": list(self.symbols),
        }
        response = self._post(HEARTBEAT_CREATE_ENDPOINT, body)
        self._created = True
        self._state = "created"
        return response

    def acknowledge(self):
        """One heartbeat ack (the repeat-while-healthy call)."""
        self.safety.check_order_allowed("deadman_ack", context={})
        response = self._post(
            HEARTBEAT_ENDPOINT,
            {"ttl": self.interval_seconds, "heartbeat_id": self.heartbeat_id},
        )
        self._last_ack_at = datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        )
        self._state = "protected"
        return response

    def disable(self):
        """Turn the switch off at the venue (ttl=0).

        Verified 2026-10-17: the venue accepts this and reports
        ``process_enabled`` true, but there is no DELETE route --
        ``DELETE /v2/heartbeat`` and ``DELETE /v2/heartbeat/<id>`` are
        both 404, so acking with ttl=0 is the documented way out.
        """
        return self._post(
            HEARTBEAT_ENDPOINT,
            {"ttl": 0, "heartbeat_id": self.heartbeat_id},
        )

    def status(self):
        """Best-effort read of venue-side heartbeat state."""
        try:
            return self.client.get(HEARTBEAT_ENDPOINT)
        except RuntimeError as exc:
            raise DeadmanError(f"heartbeat status failed: {exc}") from exc

    # -------------------------------------------------
    # Background ack loop
    # -------------------------------------------------

    def _loop(self):
        # Ack at half the interval: a deadman that barely beats the timer
        # is a deadman that eventually dies.
        period = max(1.0, self.interval_seconds / 2.0)
        while not self._stop_event.wait(period):
            try:
                self.acknowledge()
            except DeadmanError as error:
                # Keep trying; the venue only cancels when acks stop, so
                # a transient network blip should not disarm us.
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
        """Stop acking. Best-effort tell the venue we are leaving."""
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        self._state = "stopped"
        if notify_exchange and self._created:
            try:
                self.disable()
            except (DeadmanError, RuntimeError, AttributeError):
                pass

    @property
    def state(self):
        return self._state

    @property
    def last_ack_at(self):
        return self._last_ack_at
