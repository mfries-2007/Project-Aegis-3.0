"""Uptime snapshot: the one owner of the keepalive dashboard evidence.

Covers the three artifacts the panel renders — heartbeat (with the
session-runtime clock), watchdog relaunches today, learning rows today —
including the fail-open behavior on missing/malformed files and the
relaunch-line regex that must match BOTH the old .bat format and the
current ISO-stamp watchdog.ps1 format.
"""

import json
from datetime import datetime, timedelta, timezone

from app.services import uptime_snapshot as mod


def _now():
    return datetime(2026, 9, 26, 12, 0, 0, tzinfo=timezone.utc)


def test_heartbeat_reads_liveness_and_session_clock(tmp_path, monkeypatch):
    hb = tmp_path / "app_heartbeat.json"
    started = _now() - timedelta(hours=3)
    hb.write_text(
        json.dumps(
            {
                "at": (_now() - timedelta(seconds=42)).isoformat(),
                "started_at": started.isoformat(),
                "pid": 1234,
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "HEARTBEAT_PATH", hb)
    snap = mod.heartbeat_snapshot(_now())
    assert snap["seconds_since_beat"] == 42
    assert snap["stale"] is False
    assert snap["pid"] == 1234
    assert snap["session_seconds"] == 3 * 3600


def test_heartbeat_fail_open_on_missing_file(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "HEARTBEAT_PATH", tmp_path / "nope.json")
    snap = mod.heartbeat_snapshot(_now())
    assert snap == {
        "seconds_since_beat": None,
        "stale": True,
        "pid": None,
        "session_seconds": None,
    }


def test_heartbeat_stale_after_ten_minutes(tmp_path, monkeypatch):
    hb = tmp_path / "app_heartbeat.json"
    hb.write_text(
        json.dumps(
            {"at": (_now() - timedelta(minutes=11)).isoformat(), "pid": 1}
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(mod, "HEARTBEAT_PATH", hb)
    snap = mod.heartbeat_snapshot(_now())
    assert snap["stale"] is True
    # No started_at in the file (pre-2026-09-26 writer): session clock None.
    assert snap["session_seconds"] is None


def test_relaunches_today_counts_both_line_formats(tmp_path, monkeypatch):
    log = tmp_path / "watchdog.log"
    lines = [
        # current watchdog.ps1 ISO format
        "2026-09-26T09:41:12+00:00Z RELAUNCHED (heartbeat age 943s > 600s)",
        # legacy .bat format
        "[09/25/2026 21:18:03.11] RELAUNCHED (heartbeat stale)",
        "2026-09-24T08:00:00+00:00Z RELAUNCHED (heartbeat age 700s > 600s)",
        "noise line without the keyword",
    ]
    log.write_text("\n".join(lines) + "\n", encoding="utf-8")
    monkeypatch.setattr(mod, "WATCHDOG_LOG", log)
    assert mod.relaunches_today(_now()) == 1


def test_rows_today_counts_distinct_utc_dates(tmp_path, monkeypatch):
    idx = tmp_path / "index.jsonl"
    rows = []
    for ts in ("2026-09-26T01:00:00", "2026-09-26T03:00:00", "2026-09-25T23:00:00"):
        rows.append(json.dumps({"closed_at": ts}))
    idx.write_text("\n".join(rows) + "\n", encoding="utf-8")
    monkeypatch.setattr(mod, "LEARNING_INDEX", idx)
    assert mod.rows_today(_now()) == 2


def test_snapshot_aggregates_fail_open(tmp_path, monkeypatch):
    monkeypatch.setattr(mod, "HEARTBEAT_PATH", tmp_path / "nope.json")
    monkeypatch.setattr(mod, "WATCHDOG_LOG", tmp_path / "nope.log")
    monkeypatch.setattr(mod, "LEARNING_INDEX", tmp_path / "nope.jsonl")
    snap = mod.snapshot(_now())
    assert snap["heartbeat"]["stale"] is True
    assert snap["relaunches_today"] == 0
    assert snap["rows_today"] == 0


def test_format_duration_none_safe():
    assert mod.format_duration(None) == "—"
    assert mod.format_duration(3723) == "1:02:03"
