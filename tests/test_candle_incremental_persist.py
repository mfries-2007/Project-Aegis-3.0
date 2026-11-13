"""A collector that hands the writer its whole window must not rewrite history.

Measured 2026-11-13: 18 series x 999 rewritten rows every few seconds out-ran
the writer (queue depth 242, archive 5-14 min stale), which then triggered
re-fetches and more writes. Only rows at the stored edge can be new.
"""
import sys

sys.path.insert(0, ".")

from storage.database.candle_database import CandleDatabase


def _candles(start, count):
    return [
        {"time": start + 60 * i, "open": 1.0, "high": 2.0, "low": 0.5,
         "close": 1.5, "volume": 10.0}
        for i in range(count)
    ]


def test_overlapping_window_only_writes_the_edge(tmp_path, monkeypatch):
    monkeypatch.setattr(CandleDatabase, "DB_PATH", tmp_path / "probe.db")
    monkeypatch.setattr(CandleDatabase, "WRITE_TIMEOUT", 5.0, raising=False)
    db = CandleDatabase()
    if True:
        db.save_many("DOGEUSD", "1m", _candles(1_700_000_000, 200), wait=True)

        # Same window again plus two new bars: at most a handful of rows can be
        # written, and it must not fail or duplicate.
        window = _candles(1_700_000_000 + 60 * 100, 102)
        assert db.save_many("DOGEUSD", "1m", window, wait=True) <= 6

        rows = db.connection.execute(
            "SELECT COUNT(*), MAX(time) FROM candles WHERE symbol='DOGEUSD'"
        ).fetchone()
        assert rows[0] == 202
        assert rows[1] == 1_700_000_000 + 60 * 201

        # A correction inside the overlap window still lands.
        fixed = dict(_candles(1_700_000_000 + 60 * 200, 1)[0], close=9.0)
        db.save_many("DOGEUSD", "1m", [fixed], wait=True)
        close = db.connection.execute(
            "SELECT close FROM candles WHERE symbol='DOGEUSD' AND time=?",
            (fixed["time"],),
        ).fetchone()[0]
        assert close == 9.0
