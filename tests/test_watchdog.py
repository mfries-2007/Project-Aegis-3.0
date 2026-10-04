"""The watchdog must catch the two failures that are currently invisible.

1. The app dies. Nothing reports it; the operator finds out hours later
   by noticing a position is unmanaged.
2. The app is alive but has stopped trading. This is the dangerous one:
   panels refresh, the clock ticks, REJECT rows keep appearing, and the
   system looks perfectly healthy while doing nothing. Measured on
   2026-10-02 the live system produced zero valid candidates and nothing
   anywhere said so.

These tests drive `evaluate()` against synthetic heartbeats and trade
ledgers so every verdict is pinned, including the boundaries.
"""

import json

import pytest

from core import watchdog


def _heartbeat(tmp_path, age_seconds=0.0, last_tick_seconds=None, **extra):
    import time

    path = tmp_path / "heartbeat.json"
    payload = {
        "at": time.time() - age_seconds,
        "pid": 1234,
        "last_tick_seconds": last_tick_seconds,
    }
    payload.update(extra)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _ledger(tmp_path, opened_ago_hours, name="trades.jsonl"):
    import time
    from datetime import datetime, timezone

    path = tmp_path / name
    stamp = datetime.fromtimestamp(
        time.time() - opened_ago_hours * 3600, timezone.utc
    ).isoformat()
    path.write_text(
        json.dumps({"opened_at": stamp, "id": "x", "status": "closed"}) + "\n",
        encoding="utf-8",
    )
    return path


# -------------------------------------------------
# Dead
# -------------------------------------------------

def test_no_heartbeat_at_all_is_dead(tmp_path):
    report = watchdog.evaluate(heartbeat_path=tmp_path / "missing.json")
    assert report["status"] == watchdog.DEAD
    assert "heartbeat" in report["detail"]


def test_stale_heartbeat_is_dead(tmp_path):
    path = _heartbeat(tmp_path, age_seconds=600)
    report = watchdog.evaluate(heartbeat_path=path, now=None)
    assert report["status"] == watchdog.DEAD


def test_corrupt_heartbeat_is_dead_not_a_crash(tmp_path):
    path = tmp_path / "heartbeat.json"
    path.write_text("{not json", encoding="utf-8")
    report = watchdog.evaluate(heartbeat_path=path)
    assert report["status"] == watchdog.DEAD


# -------------------------------------------------
# Hung
# -------------------------------------------------

def test_fresh_heartbeat_with_slow_tick_is_hung(tmp_path):
    path = _heartbeat(tmp_path, age_seconds=5, last_tick_seconds=300)
    report = watchdog.evaluate(heartbeat_path=path)
    assert report["status"] == watchdog.HUNG
    assert "300s" in report["detail"]


def test_healthy_tick_is_not_hung(tmp_path):
    path = _heartbeat(tmp_path, age_seconds=5, last_tick_seconds=2.9)
    ledger = _ledger(tmp_path, opened_ago_hours=1)
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=ledger)
    assert report["status"] == watchdog.OK


# -------------------------------------------------
# Not trading
# -------------------------------------------------

def test_alive_but_no_trade_for_24h_is_flagged(tmp_path):
    path = _heartbeat(tmp_path, age_seconds=5)
    ledger = _ledger(tmp_path, opened_ago_hours=25)
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=ledger)
    assert report["status"] == watchdog.NO_TRADES
    assert "25" in report["detail"]


def test_trade_just_under_threshold_is_ok(tmp_path):
    path = _heartbeat(tmp_path, age_seconds=5)
    ledger = _ledger(tmp_path, opened_ago_hours=23)
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=ledger)
    assert report["status"] == watchdog.OK


def test_recent_trade_suppresses_the_alert(tmp_path):
    path = _heartbeat(tmp_path, age_seconds=5)
    ledger = _ledger(tmp_path, opened_ago_hours=0.1)
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=ledger)
    assert report["status"] == watchdog.OK


# -------------------------------------------------
# Trade scanning
# -------------------------------------------------

def test_never_traded_does_not_claim_staleness(tmp_path):
    """No trades at all is a different state from stale trades.

    A brand-new install has never traded; saying "last entry 999 h ago"
    would be a lie that trains the operator to ignore the alert.
    """
    path = _heartbeat(tmp_path, age_seconds=5)
    empty = tmp_path / "empty.jsonl"
    empty.write_text("", encoding="utf-8")
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=empty)
    assert report["status"] == watchdog.OK
    assert report["seconds_since_trade"] is None


def test_malformed_ledger_lines_are_skipped(tmp_path):
    path = _heartbeat(tmp_path, age_seconds=5)
    ledger = _ledger(tmp_path, opened_ago_hours=1)
    with ledger.open("a", encoding="utf-8") as handle:
        handle.write("{broken\n\n")
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=ledger)
    assert report["seconds_since_trade"] is not None


def test_epoch_timestamps_are_accepted(tmp_path):
    import time

    path = _heartbeat(tmp_path, age_seconds=5)
    ledger = tmp_path / "epoch.jsonl"
    ledger.write_text(
        json.dumps({"opened_at": time.time() - 3600}) + "\n", encoding="utf-8"
    )
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=ledger)
    assert report["seconds_since_trade"] is not None


def test_newest_entry_wins_not_the_last_line(tmp_path):
    import time

    path = _heartbeat(tmp_path, age_seconds=5)
    ledger = tmp_path / "unordered.jsonl"
    rows = [
        {"opened_at": time.time() - 100000},
        {"opened_at": time.time() - 60},
        {"opened_at": time.time() - 50000},
    ]
    ledger.write_text(
        "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
    )
    report = watchdog.evaluate(heartbeat_path=path, trade_ledger=ledger)
    assert report["seconds_since_trade"] < 300, (
        "must scan every row for the newest entry, not trust file order"
    )


# -------------------------------------------------
# Writing
# -------------------------------------------------

def test_write_heartbeat_roundtrips(tmp_path):
    path = tmp_path / "hb.json"
    written = watchdog.write_heartbeat(
        last_tick_seconds=1.5, path=path, extra={"mode": "SWING"}
    )
    assert written["last_tick_seconds"] == 1.5
    read_back = watchdog.read_heartbeat(path)
    assert read_back["mode"] == "SWING"


def test_write_heartbeat_never_raises_on_a_bad_path(tmp_path):
    """A watchdog must never be the reason a tick fails."""
    blocker = tmp_path / "not_a_dir"
    blocker.write_text("x", encoding="utf-8")
    watchdog.write_heartbeat(path=blocker / "nested" / "hb.json")


def test_cli_exit_code_signals_unhealthiness(tmp_path, monkeypatch):
    import core.watchdog as wd

    path = _heartbeat(tmp_path, age_seconds=10_000)
    monkeypatch.setattr(wd, "HEARTBEAT_PATH", path)
    monkeypatch.setattr(
        wd, "STATUS_PATH", tmp_path / "status.json"
    )
    assert wd.main(["--exit-nonzero"]) == 1
