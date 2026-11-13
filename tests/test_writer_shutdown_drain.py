"""Queued writes must land when the app shuts down.

Candle persists became fire-and-forget so a 999-row batch or a checkpoint is
nobody's latency. The cost: anything still sitting in the writer queue when the
process goes away is lost silently -- no error, no row, an archive that is just
quietly behind. `drain()`/`shutdown()` are the answer, and these tests hold them
to it: everything enqueued before the call must be in the database afterwards.

Every test runs on its own temp database. Nothing here opens the live archive.
"""

import sqlite3

import pytest

from storage.database.candle_database import CandleDatabase
from storage.database.writer_queue import WriterBusy, shutdown_writers, writer_for


def _batch(start, rows=60):
    return [{"time": start + i * 60, "open": 1.0, "high": 1.01, "low": 0.99,
             "close": 1.0, "volume": 1.0} for i in range(rows)]


def _count(path):
    connection = sqlite3.connect(str(path), timeout=10)
    try:
        return connection.execute(
            "SELECT COUNT(*) FROM candles WHERE symbol = 'TESTUSD'"
        ).fetchone()[0]
    finally:
        connection.close()


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """A CandleDatabase whose file is a temp database, not the live archive."""
    path = tmp_path / "writer.db"
    monkeypatch.setattr(CandleDatabase, "DB_PATH", path)
    db = CandleDatabase()
    yield db
    try:
        db.connection.close()
    except sqlite3.Error:
        pass


def test_enqueued_async_writes_land_after_shutdown(temp_db):
    batches = 25
    for index in range(batches):
        temp_db.save_many(
            "TESTUSD", "1m", _batch(1_800_000_000 + index * 100_000), wait=False
        )

    assert shutdown_writers(30.0) is True
    assert _count(temp_db.DB_PATH) == batches * 60, "queued candle rows were dropped"


def test_drain_returns_true_when_nothing_is_queued(temp_db):
    temp_db.save_many("TESTUSD", "1m", _batch(1_700_000_000))
    writer = temp_db._writer
    assert writer.drain(10.0) is True
    assert writer.depth == 0
    assert writer.stats["jobs"] >= 1


def test_submit_after_shutdown_is_refused(tmp_path):
    writer = writer_for(tmp_path / "closed.db")
    writer.submit_async(lambda connection: None)
    assert writer.shutdown(10.0) is True

    with pytest.raises(WriterBusy):
        writer.submit_async(lambda connection: None)
    with pytest.raises(WriterBusy):
        writer.submit(lambda connection: None, timeout=1.0)


def test_backlog_and_latency_are_reported(capsys, temp_db):
    """A backlog has to be visible in the log before callers start timing out."""
    for index in range(3):
        temp_db.save_many("TESTUSD", "1m", _batch(1_700_000_000 + index * 10_000))

    writer = temp_db._writer
    writer._last_stats = 0.0                      # force the periodic line
    capsys.readouterr()
    writer._report()
    out = capsys.readouterr().out
    assert "[WRITER]" in out and "depth=" in out and "p50=" in out, out
    assert "jobs=3" in out, out
