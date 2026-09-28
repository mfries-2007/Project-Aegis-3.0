"""Round-window guard (backtesting.dated_export.is_round_running).

Long research jobs must never steal the machine from a backtest round:
the 2026-09-27 Kronos oracle ran 16.3h wall time because it overlapped
the scheduled round. These tests pin the guard's three inputs.
"""

from unittest.mock import patch

from backtesting import dated_export


def test_round_running_when_lock_fresh(tmp_path, monkeypatch):
    lock = tmp_path / "round.lock"
    lock.write_text("123\n")
    monkeypatch.setattr(dated_export, "RUNNER_LOCK", lock)
    # Fresh mtime (just written) -> active.
    assert dated_export.is_round_running() is True


def test_round_running_when_a_leg_heartbeats(tmp_path, monkeypatch):
    import time

    # Stale/absent lock, but a progress heartbeat written 10s ago.
    lock = tmp_path / "missing.lock"
    monkeypatch.setattr(dated_export, "RUNNER_LOCK", lock)
    entry = {
        "status": "running",
        "stale": False,
        "age_seconds": 10.0,
        "symbol": "BTCUSD",
    }
    with patch(
        "backtesting.progress.load_progress_files", return_value=[entry]
    ):
        assert dated_export.is_round_running() is True


def test_round_not_running_when_idle(tmp_path, monkeypatch):
    lock = tmp_path / "missing.lock"
    monkeypatch.setattr(dated_export, "RUNNER_LOCK", lock)
    with patch("backtesting.progress.load_progress_files", return_value=[]):
        assert dated_export.is_round_running() is False


def test_stale_heartbeat_does_not_count(tmp_path, monkeypatch):
    lock = tmp_path / "missing.lock"
    monkeypatch.setattr(dated_export, "RUNNER_LOCK", lock)
    entry = {
        "status": "running",
        "stale": True,  # no heartbeat for > STALE_AFTER_SECONDS
        "age_seconds": 999.0,
    }
    with patch(
        "backtesting.progress.load_progress_files", return_value=[entry]
    ):
        assert dated_export.is_round_running() is False
