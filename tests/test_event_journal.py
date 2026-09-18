"""Tests for the hash-chained execution event journal."""

import json

import execution.event_journal as journal_module
from execution.event_journal import append_event, verify_chain


def test_append_and_verify_round_trip(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setattr(journal_module, "EVENTS_PATH", path)
    for kind in ("ATTEMPT", "SEND", "REJECTED"):
        append_event(kind, {"symbol": "BTCUSD"}, path=path)
    result = verify_chain(path=path)
    assert result == {"events": 3, "ok": True, "first_break": None}


def test_chain_links_records(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setattr(journal_module, "EVENTS_PATH", path)
    first = append_event("ATTEMPT", {"n": 1}, path=path)
    second = append_event("SEND", {"n": 2}, path=path)
    records = [json.loads(line) for line in path.read_text().splitlines()]
    assert records[0]["prev_hash"] == ""
    assert records[1]["prev_hash"] == first["integrity_hash"]
    assert len(second["integrity_hash"]) == 64


def test_tamper_detection(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setattr(journal_module, "EVENTS_PATH", path)
    append_event("ATTEMPT", {"symbol": "BTCUSD"}, path=path)
    append_event("SEND", {"symbol": "BTCUSD"}, path=path)
    lines = path.read_text().splitlines()
    record = json.loads(lines[0])
    record["symbol"] = "ETHUSD"  # edit history in place
    lines[0] = json.dumps(record, sort_keys=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    result = verify_chain(path=path)
    assert result["ok"] is False
    assert result["first_break"] == 0


def test_deletion_breaks_chain(tmp_path, monkeypatch):
    path = tmp_path / "events.jsonl"
    monkeypatch.setattr(journal_module, "EVENTS_PATH", path)
    append_event("ATTEMPT", {"n": 1}, path=path)
    append_event("SEND", {"n": 2}, path=path)
    lines = path.read_text().splitlines()
    path.write_text(lines[1] + "\n", encoding="utf-8")  # drop first record
    result = verify_chain(path=path)
    assert result["ok"] is False
    assert result["first_break"] == 0


def test_append_failure_never_raises(tmp_path, monkeypatch):
    # A directory where the file should be makes the open() fail.
    blocker = tmp_path / "events.jsonl"
    blocker.mkdir()
    monkeypatch.setattr(journal_module, "EVENTS_PATH", blocker)
    record = append_event("ATTEMPT", {"n": 1}, path=blocker)
    assert record["persisted"] is False
    assert "persist_error" in record


def test_verify_missing_file_is_clean(tmp_path):
    result = verify_chain(path=tmp_path / "nope.jsonl")
    assert result == {"events": 0, "ok": True, "first_break": None}
