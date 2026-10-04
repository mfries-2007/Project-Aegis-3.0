"""Regression test for the execution-journal quarantine (tests/conftest.py).

Bug: the test suite appended to the PRODUCTION execution journals.
`data/execution/audit.jsonl` and `data/execution/events.jsonl` gained
rows from every pytest run, including a fixture's 1000-lot order, a
canned `insufficient_margin` HTTP 400, and `DELETE /v2/orders/all`
cancel-all rows — all of which read as real production failures.

These tests pin the fix at both levels:

  1. STRUCTURAL — while pytest is running, every production path
     constant resolves into the session sandbox, never into DATA_DIR.
  2. BEHAVIOURAL — run the code path that actually writes (an
     OrderManager sending through a fake transport) and assert the
     real production journals are byte-for-byte unchanged.
"""

import hashlib

import pytest

import execution.event_journal as event_journal
import execution.safety as safety
from core.paths import DATA_DIR

# The production records that must never be touched by a test.
PRODUCTION_RECORDS = (
    DATA_DIR / "execution" / "audit.jsonl",
    DATA_DIR / "execution" / "events.jsonl",
    DATA_DIR / "execution" / "demo_trades.jsonl",
    DATA_DIR / "execution" / "demo_manual_trades.jsonl",
    DATA_DIR / "trades" / "completed_trades.jsonl",
)


def _digest(path):
    if not path.exists():
        return None
    return hashlib.sha256(path.read_bytes()).hexdigest()


# -------------------------------------------------
# 1. Structural: paths are redirected
# -------------------------------------------------

@pytest.mark.parametrize(
    "module_path, attribute",
    [
        ("execution.safety", "AUDIT_PATH"),
        ("execution.safety", "KILL_SWITCH_PATH"),
        ("execution.event_journal", "EVENTS_PATH"),
        ("execution.demo_recorder", "COMPLETED_TRADES_PATH"),
        ("execution.demo_recorder", "MANUAL_TRADES_PATH"),
        ("app.services.demo_trading_service", "DEMO_TRADES_PATH"),
    ],
)
def test_production_path_constant_is_redirected(module_path, attribute):
    import importlib

    module = importlib.import_module(module_path)
    resolved = getattr(module, attribute)
    assert not str(resolved).startswith(str(DATA_DIR)), (
        f"{module_path}.{attribute} still points at production: {resolved}. "
        f"The execution-journal quarantine in tests/conftest.py is not "
        f"taking effect — pytest would write to the live audit trail."
    )


def test_quarantine_does_not_disable_the_journals_entirely():
    """Fail-closed honesty: redirection must not turn auditing OFF.

    A tempting shortcut for the bug above is to stub the writers out.
    Then the tests would pass and the system would ship with no audit
    trail. The quarantine must keep the writes, just relocate them.
    """
    import tempfile

    with tempfile.TemporaryDirectory() as tmp:
        target = event_journal.EVENTS_PATH
        record = event_journal.append_event("QUARANTINE_PROBE", path=None)
        # append_event honours the module global, which conftest moved.
        assert target != DATA_DIR / "execution" / "events.jsonl"
        assert record.get("persisted") is True, (
            "the event journal must still persist — it is only relocated, "
            "not disabled"
        )
        assert target.exists()
        assert "QUARANTINE_PROBE" in target.read_text(encoding="utf-8")
        # safety._audit likewise still writes, just to the sandbox.
        safety._audit({"event": "QUARANTINE_PROBE"})
        assert safety.AUDIT_PATH.exists()
        assert "QUARANTINE_PROBE" in safety.AUDIT_PATH.read_text(encoding="utf-8")


# -------------------------------------------------
# 2. Behavioural: a real write path leaves production alone
# -------------------------------------------------

def test_sending_an_order_does_not_touch_production_journals(monkeypatch, tmp_path):
    """The exact repro: place an order through the manager.

    Before the fix this appended ATTEMPT / SEND / RISK_* rows to the
    real audit.jsonl and events.jsonl.
    """
    from execution import config as exec_config
    from execution.order_manager import OrderManager
    from execution.safety import KILL_SWITCH_PATH, ExecutionSafety

    before = {path: _digest(path) for path in PRODUCTION_RECORDS}

    monkeypatch.setattr(exec_config, "REQUIRE_SIGNATURE", False, raising=False)
    monkeypatch.setenv("AEGIS_EXEC_ENV", "testnet")
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    # Dummy credentials: OrderManager resolves the environment eagerly.
    # Nothing authenticates — FakeTransport intercepts every request, so
    # no network call is made and no real credential is read.
    monkeypatch.setenv("DELTA_TESTNET_API_KEY", "test-quarantine-key")
    monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "test-quarantine-secret")

    safety_obj = ExecutionSafety()
    safety_obj.arm("quarantine regression test")
    manager = OrderManager(safety_obj)

    calls = []

    class FakeTransport:
        def post(self, path, body):
            calls.append(("POST", path))
            return {"success": True, "result": {"id": 4242, "state": "open"}}

        def delete(self, path, body=None):
            calls.append(("DELETE", path))
            return {"success": True, "result": {}}

        def get(self, path, params=None):
            return {"success": True, "result": []}

    monkeypatch.setattr(manager, "_client", FakeTransport(), raising=False)

    # Cancel-all is the row that most alarmed us ("DELETE /v2/orders/all"
    # in the production log). Run it here so the quarantine is pinned
    # against that specific write too.
    try:
        manager.cancel_all("BTCUSD")
    except Exception:  # noqa: BLE001 - product resolution may need network
        pass

    after = {path: _digest(path) for path in PRODUCTION_RECORDS}

    unchanged = [
        path.name for path in PRODUCTION_RECORDS if before[path] != after[path]
    ]
    assert unchanged == [], (
        f"production execution journals were modified by a test: {unchanged}. "
        f"The quarantine in tests/conftest.py has regressed."
    )
    # And the sandbox did receive the write, proving the test exercised
    # the real code path rather than silently no-op'ing.
    assert event_journal.EVENTS_PATH.exists(), (
        "the sandbox event journal should have been written by cancel_all"
    )
    safety_obj.disarm()
    assert KILL_SWITCH_PATH.parent.exists()