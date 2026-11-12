"""A database lock must not freeze the analysis tick.

The analysis path writes through open_trade() -> save_open() -> save(). It used
to do that on its own connection with a 30 s busy_timeout, so a checkpoint (or
any other writer) could stall the tick for 30 s -- worse for the GUI than an
error, because the panel simply stops redrawing. Writes are now queued to the
single writer thread and the caller gives up after WRITE_TIMEOUT with a
WriterBusy error.
"""

import sqlite3
import time

import pytest

from storage.database.trade_database import TradeDatabase
from storage.database.writer_queue import WriterBusy


def _trade():
    return {"symbol": "TESTUSD", "strategy": "probe", "side": "BUY",
            "entry": 1.0, "timestamp": 1_700_000_000, "opened_at": 1_700_000_000}


def test_trade_write_fails_fast_instead_of_waiting_on_the_lock(tmp_path):
    db = TradeDatabase(db_path=tmp_path / "trades.db")
    assert db.WRITE_TIMEOUT <= 2.0, "the analysis path must not wait long"

    # The read connection the tick holds must not be patient either.
    busy_ms = db.connection.execute("PRAGMA busy_timeout").fetchone()[0]
    assert busy_ms == 2000, f"analysis-path busy_timeout is {busy_ms} ms"

    blocker = sqlite3.connect(db.DB_PATH, timeout=0)
    blocker.execute("BEGIN IMMEDIATE")          # hold the write lock
    try:
        started = time.perf_counter()
        with pytest.raises(WriterBusy):
            db.save_open(_trade())
        elapsed = time.perf_counter() - started
        assert elapsed < db.WRITE_TIMEOUT + 1.0, (
            f"the tick waited {elapsed:.1f}s on a locked database"
        )
        assert db.writer.stats["busy"] >= 1
    finally:
        blocker.rollback()
        blocker.close()

    # The queue survives the timeout: the next write goes through normally.
    trade = _trade()
    row_id = db.save_open(trade)
    assert row_id and trade["id"] == row_id
    assert any(r["symbol"] == "TESTUSD" for r in db.all())


def test_a_queued_write_still_lands_after_the_lock_is_released(tmp_path):
    """Failing fast must not poison the writer thread."""
    db = TradeDatabase(db_path=tmp_path / "trades2.db")
    blocker = sqlite3.connect(db.DB_PATH, timeout=0)
    blocker.execute("BEGIN IMMEDIATE")
    with pytest.raises(WriterBusy):
        db.save_open(_trade())
    blocker.rollback()
    blocker.close()

    first = db.save_open(_trade())
    second = db.save_open(_trade())
    assert second == first + 1, "writer thread did not resume after the lock"
