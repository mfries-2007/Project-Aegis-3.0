"""Pin the 2026-10-28 deadman fixes (measured on Delta testnet).

Three venue behaviours were measured during the kill-the-process drill
series and each one is a test here:

1. ttl=0 alone does NOT disarm a venue switch -- disable() must also
   re-register the id with an unreachable unhealthy_count
   (999999), because ttl=0-disabled switches kept cancelling resting
   orders (reason ``cancelled_due_to_deadman_switch_trigger``).
2. A second /v2/heartbeat/create on an existing id trips the switch,
   so start() must not re-create an id the caller already created.
3. stop() disables (ttl=0 + neutralise) best-effort and never raises.

Docstring evidence: execution/deadman.py "MEASURED BEHAVIOUR" block.
"""

import threading

import execution.deadman as deadman
from execution.deadman import DeadmanSwitch


class _FakeSafety:
    def __init__(self):
        self.actions = []

    def check_order_allowed(self, action, context=None):
        self.actions.append(action)
        return context or {}


class _FakeClient:
    def __init__(self):
        self.posts = []
        self.gone = threading.Event()

    def post(self, path, body=None):
        self.posts.append((path, body))
        return {"success": True, "result": {}}

    def get(self, path, params=None):
        return {"success": True, "result": []}

    def posts_to(self, path):
        return [body for p, body in self.posts if p == path]


def _switch(monkeypatch, **kwargs):
    monkeypatch.setattr(deadman, "kill_switch_present", lambda: False)
    safety = _FakeSafety()
    client = _FakeClient()
    defaults = dict(interval_seconds=30, heartbeat_id="t-deadman-1",
                    symbols=("XRPUSD",))
    defaults.update(kwargs)
    return DeadmanSwitch(safety, client, **defaults), safety, client


def test_disable_sends_ttl_zero_then_a_neutralizing_recreate(monkeypatch):
    """ttl=0 is kept, but the disarm is the unreachable re-create."""
    switch, _safety, client = _switch(monkeypatch)

    switch.disable()

    acks = client.posts_to(deadman.HEARTBEAT_ENDPOINT)
    creates = client.posts_to(deadman.HEARTBEAT_CREATE_ENDPOINT)
    # The documented disable still happens first.
    assert acks and acks[0] == {"ttl": 0, "heartbeat_id": "t-deadman-1"}
    # The disarm: same id re-registered with an unreachable count.
    assert len(creates) == 1
    body = creates[0]
    assert body["heartbeat_id"] == "t-deadman-1"
    assert body["config"] == [{
        "action": "cancel_orders",
        "unhealthy_count": deadman.NEUTRALIZE_UNHEALTHY_COUNT,
    }]
    assert deadman.NEUTRALIZE_UNHEALTHY_COUNT >= 999999
    assert body["product_symbols"] == ["XRPUSD"]


def test_disable_survives_a_failed_neutralize(monkeypatch):
    """A neutralise failure must not raise out of stop()."""
    switch, _safety, client = _switch(monkeypatch)
    real_post = client.post

    def flaky(path, body=None):
        if path == deadman.HEARTBEAT_CREATE_ENDPOINT:
            raise RuntimeError("venue 500")
        return real_post(path, body=body)

    client.post = flaky
    switch.disable()  # must not raise
    # ttl=0 still went out even though the neutralise failed.
    assert client.posts_to(deadman.HEARTBEAT_ENDPOINT)[0]["ttl"] == 0


def test_start_does_not_recreate_an_already_created_id(monkeypatch):
    """create() then start() must send exactly ONE create (double-create
    trips the venue switch and cancels resting orders, measured 2s)."""
    switch, safety, client = _switch(monkeypatch)

    switch.create()
    switch.start()
    try:
        assert len(client.posts_to(deadman.HEARTBEAT_CREATE_ENDPOINT)) == 1
        # the ack thread is running (it would ack at TTL/2 cadence)
        assert switch._thread is not None and switch._thread.is_alive()
    finally:
        switch.stop(notify_exchange=False)

    assert safety.actions.count("deadman_create") == 1


def test_start_creates_when_nothing_exists_yet(monkeypatch):
    switch, _safety, client = _switch(monkeypatch)
    switch.start()
    try:
        assert len(client.posts_to(deadman.HEARTBEAT_CREATE_ENDPOINT)) == 1
    finally:
        switch.stop(notify_exchange=False)


def test_stop_disables_and_never_raises(monkeypatch):
    switch, _safety, client = _switch(monkeypatch)
    switch.start()
    assert switch.state in ("created", "protected")

    switch.stop()  # notify_exchange=True: ttl=0 + neutralise

    assert switch.state == "stopped"
    assert switch._thread is None
    assert client.posts_to(deadman.HEARTBEAT_ENDPOINT)[-1]["ttl"] == 0
    # neutralising re-create landed as part of the stop
    assert client.posts_to(deadman.HEARTBEAT_CREATE_ENDPOINT)[-1]["config"][0][
        "unhealthy_count"] == deadman.NEUTRALIZE_UNHEALTHY_COUNT


def test_stop_without_notify_exchange_sends_nothing_more(monkeypatch):
    switch, _safety, client = _switch(monkeypatch)
    switch.start()
    before = len(client.posts)

    switch.stop(notify_exchange=False)

    assert len(client.posts) == before
    assert switch.state == "stopped"
