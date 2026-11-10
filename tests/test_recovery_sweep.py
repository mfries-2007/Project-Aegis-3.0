"""Phase-12 Step C -- the startup orphan sweep (execution/recovery_sweep.py).

The property under test, from `docs/Phases.md` Step C: after a process
dies with a resting order, the NEXT armed process removes it. The
exchange deadman was measured NOT to do this within 2h (2026-10-28
kill-drill series, execution/deadman.py findings), so this sweep is
the control that carries the gate on the unattended relaunch path.

No network, no credentials: the client and safety layer are fakes.
"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from execution import safety as safety_module
from execution.recovery_sweep import (
    CLIENT_ORDER_ID_PREFIX,
    sweep_startup_orphans,
)
from execution.safety import ExecutionBlocked


class _FakeSafety:
    def __init__(self, armed=True):
        self.armed = armed
        self.checks = []

    def check_order_allowed(self, action, context=None):
        if not self.armed:
            raise ExecutionBlocked("not armed")
        self.checks.append(action)
        return context or {}


class _FakeClient:
    """Venue: rows answer get_live_orders(); DELETE removes by id."""

    def __init__(self, rows):
        self.rows = [dict(row) for row in rows]
        self.deletes = []

    def get_live_orders(self):
        return {"result": [dict(row) for row in self.rows]}

    def _request(self, method, path, body=None):
        self.deletes.append((method, path, dict(body or {})))
        self.rows = [row for row in self.rows
                     if str(row.get("id")) != str((body or {}).get("id"))]
        return {"success": True, "result": {}}


class _DeadClient:
    """Venue unreachable: the sweep must cancel NOTHING."""

    def get_live_orders(self):
        raise RuntimeError("connection refused")

    def _request(self, method, path, body=None):  # pragma: no cover
        raise AssertionError("must not send on an unreachable venue")


def _order(order_id, *, cid="AEGIS-DEAD-1", created="2026-10-01T10:00:00Z",
           product_id=93723):
    return {
        "id": order_id,
        "client_order_id": cid,
        "created_at": created,
        "product_id": product_id,
        "state": "open",
    }


def _absent_journal():
    """A journal path that claims nothing (replay of absent file = [])."""
    from core.paths import DATA_DIR

    return DATA_DIR / "execution" / "_no_such_journal.jsonl"


def _audit_tail(n=6):
    # Read the attribute at call time: conftest redirects
    # execution.safety.AUDIT_PATH per test, so a binding imported at
    # module scope would point at the real journal instead.
    path = safety_module.AUDIT_PATH
    lines = path.read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines[-n:] if line.strip()]


def test_the_dead_processes_orphan_is_cancelled_and_verified(tmp_path):
    """A resting AEGIS order predating this process is THE orphan."""
    client = _FakeClient([_order(1)])
    safety = _FakeSafety()
    report = sweep_startup_orphans(client, safety,
                                   journal_path=tmp_path / "absent.jsonl")

    assert report["status"] == "ok"
    assert report["cancelled"] == ["1"]
    assert report["still_open"] == []  # re-read: sent is not cancelled
    assert client.deletes == [("DELETE", "/v2/orders",
                               {"id": "1", "product_id": 93723})]
    assert "cancel_all" in safety.checks and "cancel_order" in safety.checks
    events = [row["event"] for row in _audit_tail()]
    assert "STARTUP_SWEEP" in events
    assert "STARTUP_SWEEP_CANCEL" in events
    assert "STARTUP_SWEEP_DONE" in events


def test_foreign_undated_and_this_process_orders_are_never_touched():
    now = datetime.now(timezone.utc)
    client = _FakeClient([
        _order(1, cid="HAND-PLACED"),              # foreign namespace
        _order(2, created=""),                     # undated: keep
        _order(3, created=now.isoformat()),        # this process: keep
    ])
    report = sweep_startup_orphans(client, _FakeSafety(),
                                   journal_path=_absent_journal())

    assert report["cancelled"] == []
    assert client.deletes == []
    reasons = {s["order_id"]: s["reason"] for s in report["skipped"]}
    assert reasons == {"1": "not_our_namespace",
                       "2": "undated",
                       "3": "this_process"}


def test_a_journaled_rest_is_left_for_maker_service_to_adopt(tmp_path):
    """maker_events claims it -> adoption on restart, not a sweep."""
    journal = tmp_path / "maker_events.jsonl"
    journal.write_text(
        json.dumps({"event": "REST_PLACED", "order_id": "7",
                    "symbol": "XRPUSD"}) + "\n",
        encoding="utf-8",
    )
    client = _FakeClient([_order(7)])
    report = sweep_startup_orphans(client, _FakeSafety(),
                                   journal_path=journal)

    # The reconcile split keeps it out of venue_only entirely (it is
    # confirmed_live), so the sweep neither cancels nor needs to skip it.
    assert report["cancelled"] == []
    assert report["skipped"] == []
    assert client.deletes == []


def test_unreachable_venue_cancels_nothing_and_says_so(tmp_path):
    report = sweep_startup_orphans(_DeadClient(), _FakeSafety(),
                                   journal_path=tmp_path / "absent.jsonl")

    assert report["status"] == "not_established"
    assert report["cancelled"] == []
    assert report["still_open"] == []
    assert "venue unreachable" in (report["reason"] or "")


def test_unarmed_process_is_refused_before_any_network(tmp_path):
    client = _FakeClient([_order(1)])
    with pytest.raises(ExecutionBlocked):
        sweep_startup_orphans(client, _FakeSafety(armed=False),
                              journal_path=tmp_path / "absent.jsonl")
    assert client.deletes == []


def test_dry_run_classifies_but_sends_nothing(tmp_path):
    client = _FakeClient([_order(1)])
    report = sweep_startup_orphans(client, _FakeSafety(),
                                   journal_path=tmp_path / "absent.jsonl",
                                   dry_run=True)

    assert report["dry_run"] is True
    assert report["cancelled"] == ["1"]
    assert client.deletes == []


def test_prefix_constant_is_the_real_order_namespace():
    # new_client_order_id(prefix=...) in execution/order_manager.py
    assert CLIENT_ORDER_ID_PREFIX == "AEGIS-"


# ---------------------------------------------------------------
# try_arm integration: the autostart path is where this must run
# ---------------------------------------------------------------

def _service_with(client, monkeypatch):
    from app.services.execution_safety_service import (
        ExecutionSafetyService,
    )

    service = ExecutionSafetyService()
    monkeypatch.setattr(service, "_get_manager",
                        lambda: SimpleNamespace(client=client))
    return service


def test_try_arm_runs_the_sweep_only_when_asked(monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    client = _FakeClient([_order(1)])

    service = _service_with(client, monkeypatch)
    ok, note = service.try_arm("t")  # default: no sweep (tests, toolbar)
    assert ok and client.deletes == []

    ok, note = service.try_arm("t", startup_sweep=True)
    assert ok
    assert "1 orphan order(s) cancelled" in note
    assert len(client.deletes) == 1


def test_a_failed_sweep_is_reported_in_the_note_but_arm_survives(monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    service = _service_with(_DeadClient(), monkeypatch)
    ok, note = service.try_arm("t", startup_sweep=True)

    assert ok, "a failed sweep must not refuse the arm"
    assert "NOT ESTABLISHED" in note
    assert "venue unreachable" in note
