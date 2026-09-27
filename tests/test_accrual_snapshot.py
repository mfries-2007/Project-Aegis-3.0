"""Accrual snapshot: the one owner of the accrual-health evidence.

Covers the two artifacts the panel renders — the scanner rotation
ledger (ticks today, last REJECT, last-tick age) and the paper store
(PAPER_SYSTEM rows today) — including fail-open behavior on missing
or malformed files.
"""

import json
from datetime import datetime, timedelta, timezone

from app.services import accrual_snapshot as mod


def _now():
    return datetime(2026, 9, 27, 12, 0, 0, tzinfo=timezone.utc)


def _ts(dt):
    return int(dt.timestamp())


def test_scanner_stats_counts_todays_ticks_and_reject(tmp_path, monkeypatch):
    log = tmp_path / "rotation_log.jsonl"
    yesterday = _now() - timedelta(days=1)
    rows = [
        {"ts": _ts(yesterday), "event": "REJECT", "why": "old"},  # not today
        {"ts": _ts(_now() - timedelta(seconds=90)), "event": "REJECT",
         "symbol": "BTCUSD", "mode": "SWING", "confidence": 74,
         "why": "confidence below minimum (74 < 75)"},
        {"ts": _ts(_now() - timedelta(seconds=60)), "event": "LIVENESS"},
        {"ts": _ts(_now() - timedelta(seconds=30)), "symbol": "BTCUSD",
         "ready": False},
    ]
    log.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(mod, "ROTATION_LOG", log)

    snap = mod.scanner_stats(_now())

    assert snap["ticks_today"] == 3
    assert snap["last_reject"]["symbol"] == "BTCUSD"
    assert snap["last_reject"]["confidence"] == 74
    assert "confidence below minimum" in snap["last_reject"]["why"]
    assert snap["last_reject_age"] == 90
    assert snap["seconds_since_tick"] == 30


def test_paper_rows_today_counts_open_and_closed(tmp_path, monkeypatch):
    store = tmp_path / "trades.jsonl"
    yesterday = (_now() - timedelta(days=1)).isoformat()
    rows = [
        {"symbol": "BTCUSD", "status": "OPEN",
         "opened_at": (_now() - timedelta(minutes=5)).isoformat()},
        {"symbol": "ETHUSD", "status": "CLOSED",
         "opened_at": (_now() - timedelta(hours=2)).isoformat(),
         "closed_at": (_now() - timedelta(minutes=10)).isoformat()},
        {"symbol": "SOLUSD", "status": "CLOSED", "opened_at": yesterday},
    ]
    store.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    monkeypatch.setattr(mod, "PAPER_STORE", store)

    assert mod.paper_rows_today(_now()) == 2


def test_snapshot_is_fail_open(tmp_path, monkeypatch):
    monkeypatch.setattr(
        mod, "ROTATION_LOG", tmp_path / "missing.jsonl"
    )
    monkeypatch.setattr(
        mod, "PAPER_STORE", tmp_path / "missing.jsonl"
    )

    snap = mod.snapshot(_now())

    assert snap["ticks_today"] == 0
    assert snap["last_reject"] is None
    assert snap["rows_today"] == 0


def test_malformed_lines_are_skipped(tmp_path, monkeypatch):
    log = tmp_path / "rotation_log.jsonl"
    log.write_text(
        "not json\n"
        + json.dumps({"ts": _ts(_now() - timedelta(seconds=10))})
        + "\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "ROTATION_LOG", log)

    assert mod.scanner_stats(_now())["ticks_today"] == 1
