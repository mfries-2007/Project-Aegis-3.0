"""Journaled operator decisions for maker reconcile findings.

Pins the contract of tools.maker_reconcile_decisions against the shape
the venue watch actually journals: a RECONCILE row whose venue_only
entries are {order_id, raw: {...venue order...}}.
"""

import json

import pytest

from tools import maker_reconcile_decisions as mrd


def _venue_order(order_id=2174454830, symbol="DOGEUSD", client_order_id="AEGIS-MAKER-PROBE-002"):
    return {
        "order_id": order_id,
        "raw": {
            "id": order_id,
            "product_symbol": symbol,
            "side": "buy",
            "limit_price": "0.092268",
            "state": "open",
            "client_order_id": client_order_id,
            "created_at": "2026-10-03T17:04:59.949443Z",
            "meta_data": {"post_only": True},
        },
    }


def _write_journal(tmp_path, rows):
    path = tmp_path / "maker_events.jsonl"
    path.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    return path


def _reconcile_row(entries):
    return {
        "event": "RECONCILE",
        "status": "nothing_replayed",
        "reconciled": True,
        "venue_open_count": len(entries),
        "venue_only": entries,
    }


def test_findings_read_the_wrapped_journal_shape(tmp_path):
    path = _write_journal(tmp_path, [_reconcile_row([_venue_order()])])
    pending = mrd.findings(path)
    assert len(pending) == 1
    assert mrd._venue_id(pending[0]) == 2174454830
    assert mrd._raw(pending[0])["client_order_id"] == "AEGIS-MAKER-PROBE-002"


def test_drop_resolves_the_finding_and_records_the_reason(tmp_path):
    path = _write_journal(tmp_path, [_reconcile_row([_venue_order()])])
    result = mrd.drop(2174454830, "our own rehearsal probe from Oct 3", path=path)
    assert result["status"] == "dropped"
    # Decided ids stop appearing as pending.
    assert mrd.findings(path) == []
    decisions = [r for r in mrd._rows(path) if r["event"] == "RECONCILE_DECISION"]
    assert decisions[-1]["decision"] == "DROP"
    assert "rehearsal probe" in decisions[-1]["reason"]


def test_adopt_journals_a_replayable_rest_row_and_touches_nothing(tmp_path):
    path = _write_journal(tmp_path, [_reconcile_row([_venue_order()])])
    result = mrd.adopt(2174454830, "mine: manual CLI order", path=path)
    assert result["status"] == "adopted"
    rows = mrd._rows(path)
    adopted = [r for r in rows if r["event"] == "REST_PLACED"]
    assert adopted and adopted[0]["symbol"] == "DOGEUSD"
    assert adopted[0]["order_id"] == 2174454830
    assert adopted[0]["strategy"] == "OPERATOR_ADOPTED"
    assert adopted[0]["operator"] == "adopt"
    decisions = [r for r in rows if r["event"] == "RECONCILE_DECISION"]
    assert decisions[-1]["decision"] == "ADOPT"


def test_adopting_an_unknown_id_fails_without_writing(tmp_path):
    path = _write_journal(tmp_path, [_reconcile_row([_venue_order()])])
    before = len(mrd._rows(path))
    result = mrd.adopt(999999, "wrong id on purpose", path=path)
    assert result["status"] == "not_pending"
    assert len(mrd._rows(path)) == before


def test_cancel_signs_the_venue_and_journals_the_answer(tmp_path):
    path = _write_journal(tmp_path, [_reconcile_row([_venue_order()])])

    class FakeClient:
        def delete(self, path_, params=None):
            assert str(params["id"]) == "2174454830"
            return {"result": {"id": 2174454830, "state": "cancelled"}, "success": True}

    result = mrd.cancel(2174454830, "not ours", FakeClient(), path=path)
    assert result["status"] == "cancelled"
    assert result["venue_state"] == "cancelled"
    decisions = [r for r in mrd._rows(path) if r["event"] == "RECONCILE_DECISION"]
    assert decisions[-1]["decision"] == "CANCEL"


def test_a_cancel_failure_is_journalled_not_hidden(tmp_path):
    path = _write_journal(tmp_path, [_reconcile_row([_venue_order()])])

    class Exploding:
        def delete(self, path_, params=None):
            raise RuntimeError("HTTP 400: order_not_found")

    result = mrd.cancel(2174454830, "stale probe", Exploding(), path=path)
    assert result["status"] == "cancel_failed"
    assert "order_not_found" in result["venue_error"]
    decisions = [r for r in mrd._rows(path) if r["event"] == "RECONCILE_DECISION"]
    assert decisions[-1]["decision"] == "CANCEL"
    assert "order_not_found" in decisions[-1]["venue_error"]


def test_the_cli_demands_a_reason(capsys):
    """A decision without a reason is how accidents repeat."""
    with pytest.raises(SystemExit):
        mrd.main(["--drop", "2174454830"])


def test_the_cli_refuses_two_decisions_at_once():
    with pytest.raises(SystemExit):
        mrd.main(["--drop", "1", "--adopt", "2", "--reason", "greedy"])


def test_a_second_reconcile_cycle_does_not_relightigate_a_decision(tmp_path):
    rows = [_reconcile_row([_venue_order()])]
    path = _write_journal(tmp_path, rows)
    mrd.drop(2174454830, "ours, verified", path=path)
    # The watch journals the same divergence again:
    with path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(_reconcile_row([_venue_order()])) + "\n")
    assert mrd.findings(path) == []
