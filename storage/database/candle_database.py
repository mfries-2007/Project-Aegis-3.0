"""
Candle Database
"""

from __future__ import annotations

import os
import sqlite3
import time
import threading
from pathlib import Path

from core.paths import DATA_DIR
from storage.database.writer_queue import writer_for


class CandleDatabase:


    DB_PATH = DATA_DIR / "aegis.db"

    # One writer at a time: the connection is shared across the
    # per-symbol persist threads (check_same_thread=False), and two
    # threads interleaving cursor.execute on one connection raises
    # "sqlite3.InterfaceError: bad parameter or other API misuse"
    # (2026-09-28, every 5m persist crashed under the always-on app).
    _write_lock = threading.Lock()


    def __init__(self):

        self.DB_PATH.parent.mkdir(
            parents=True,
            exist_ok=True,
        )


        # Reads only on this connection now; every write goes to the writer
        # thread, so this one never waits for a write lock.
        self.connection = sqlite3.connect(
            self.DB_PATH,
            check_same_thread=False,
            timeout=10.0,
        )
        self._writer = None
        self._last_fold = 0.0
        try:
            # WAL was previously inherited from whatever TradeDatabase happened
            # to set on the same file; state it here so the candle writer's mode
            # is not a side effect of import order.
            self.connection.execute("PRAGMA journal_mode=WAL")
            # WAL SIZE (2026-11-12). Nothing in the app ever folded the log back
            # in: SQLite's automatic checkpoint is opportunistic and gives up
            # when a reader is mid-snapshot, and the app reads constantly, so the
            # log grew to 169 MB (once 750 MB) against a 205 MB database while
            # every individual write was tiny. Checkpoint often, on the writer
            # connection, and let the file PHYSICALLY shrink: journal_size_limit
            # was 64 MB, which is why a finished checkpoint still left a 58 MB
            # file behind.
            self.connection.execute("PRAGMA wal_autocheckpoint=500")
            self.connection.execute("PRAGMA journal_size_limit=8388608")
            self.connection.execute("PRAGMA busy_timeout=30000")
        except Exception:
            pass


        self.create_table()



    # ---------------------------------
    # Create Table
    # ---------------------------------

    def create_table(self):

        cursor = self.connection.cursor()


        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS candles (

                symbol TEXT,

                resolution TEXT,

                time INTEGER,

                open REAL,

                high REAL,

                low REAL,

                close REAL,

                volume REAL,

                PRIMARY KEY(
                    symbol,
                    resolution,
                    time
                )

            )
            """
        )


        self.connection.commit()

    # ---------------------------------
    # Save Candles
    # ---------------------------------

    # The collect thread used to hold the SQLite write lock for the length of a
    # batch and let every other writer wait on it. Writes now go to the single
    # writer thread (writer_queue), so this call waits on a queue event with a
    # bounded timeout instead of on a lock with a 30 s one.
    WRITE_TIMEOUT = 10.0

    def save_many(
        self,
        symbol,
        resolution,
        candles,
        *,
        timeout=None,
        wait=True,
    ):

        if not candles:
            return 0

        if self._writer is None:
            self._writer = writer_for(self.DB_PATH)

        job = lambda connection: self._save_many_locked(
            connection,
            symbol,
            resolution,
            candles,
        )

        if not wait:
            # Background collection: enqueue and return. The writer drains in
            # order, so the archive is at most a queue behind, and nothing on a
            # latency path waits for a 999-row batch or a checkpoint.
            try:
                span = (int(candles[0]["time"]), int(candles[-1]["time"]))
            except (KeyError, TypeError, ValueError):
                span = None
            self._writer.submit_async(job, key=(symbol, resolution), span=span)
            return len(candles)

        return self._writer.submit(
            job,
            timeout=self.WRITE_TIMEOUT if timeout is None else timeout,
        )

    _RESOLUTION_SECONDS = {
        "1m": 60, "3m": 180, "5m": 300, "15m": 900, "30m": 1800,
        "1h": 3600, "2h": 7200, "4h": 14400, "6h": 21600, "12h": 43200,
        "1d": 86400, "1w": 604800,
    }

    @classmethod
    def _resolution_seconds(cls, resolution):
        return cls._RESOLUTION_SECONDS.get(str(resolution).lower(), 60)

    def _save_many_locked(
        self,
        connection,
        symbol,
        resolution,
        candles,
    ):
        """The job the writer thread runs; `connection` is the writer's own."""

        # executemany in chunks, not one execute() per row: a 999-row persist
        # used to spend 250-725 ms in the writer thread (999 statements let the
        # queue fall behind 18 series and callers timed out), and this is the
        # same SQL with one statement per 500 rows.
        statement = """
                INSERT OR REPLACE INTO candles

                (symbol, resolution, time, open, high, low, close, volume)

                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """

        # WRITE AMPLIFICATION (measured 2026-11-13): the collector hands the
        # writer its whole 999-bar window every few seconds, and the writer
        # rewrote every row of it. With 18 series that is ~18k row writes per
        # cycle, which out-ran a 4.6 jobs/s writer: depth reached 242 and the
        # archive fell 5-14 minutes behind. Only rows at or after the stored
        # edge can be new; three bars of overlap keep late corrections and
        # gaps self-healing without rewriting history.
        keep_from = None
        try:
            row = connection.execute(
                "SELECT MAX(time) FROM candles WHERE symbol = ? AND resolution = ?",
                (symbol, resolution),
            ).fetchone()
            if row and row[0] is not None:
                keep_from = int(row[0]) - 3 * self._resolution_seconds(resolution)
        except Exception:
            keep_from = None

        if keep_from is not None:
            candles = [c for c in candles if int(c["time"]) >= keep_from]
            if not candles:
                return 0

        rows = [
            (
                symbol,
                resolution,
                int(candle["time"]),
                float(candle["open"]),
                float(candle["high"]),
                float(candle["low"]),
                float(candle["close"]),
                float(candle.get("volume", 0)),
            )
            for candle in candles
        ]

        cursor = connection.cursor()
        for offset in range(0, len(rows), 500):
            cursor.executemany(statement, rows[offset:offset + 500])

        connection.commit()
        self._fold_wal(connection)
        return len(candles)



    def _fold_wal(self, connection):
        """Fold the log back into the database after a bulk write.

        A write burst leaves every page it touched in the -wal file; without a
        checkpoint the file keeps that high-water mark (and, before the size
        limit above, never gave it back). PASSIVE never blocks a reader, so it
        is safe to run on the writer thread with the app live.
        """

        try:
            # Once per 30 s at most: a checkpoint of an 8 MB log costs ~300 ms,
            # and running it after every 999-row persist made each job 450 ms
            # in the writer thread, which is how the queue fell behind and
            # callers timed out. The automatic checkpoint (500 pages) already
            # keeps the log small between folds.
            now = time.monotonic()
            if now - self._last_fold < 30.0:
                return
            wal = str(self.DB_PATH) + "-wal"
            if not os.path.exists(wal) or os.path.getsize(wal) < 4 * 1024 * 1024:
                return
            self._last_fold = now
            connection.execute("PRAGMA wal_checkpoint(PASSIVE)")
        except Exception:
            pass

    # ---------------------------------
    # Load Candles
    # ---------------------------------

    def load(

        self,

        symbol,

        resolution,

        start=None,

        end=None,

    ):


        cursor = self.connection.cursor()



        query = """

            SELECT

            time,
            open,
            high,
            low,
            close,
            volume

            FROM candles

            WHERE symbol=?

            AND resolution=?

        """


        params = [

            symbol,

            resolution,

        ]



        if start is not None:

            query += """

            AND time >= ?

            """

            params.append(
                start
            )



        if end is not None:

            query += """

            AND time <= ?

            """

            params.append(
                end
            )



        query += """

        ORDER BY time ASC

        """



        cursor.execute(
            query,
            params,
        )


        rows = cursor.fetchall()



        candles = []



        for row in rows:


            candles.append(

                {

                    "time": row[0],

                    "open": row[1],

                    "high": row[2],

                    "low": row[3],

                    "close": row[4],

                    "volume": row[5],

                }

            )



        return candles



    # ---------------------------------
    # Count
    # ---------------------------------

    def count(

        self,

        symbol,

        resolution,

    ):


        cursor = self.connection.cursor()


        cursor.execute(

            """

            SELECT COUNT(*)

            FROM candles

            WHERE symbol=?

            AND resolution=?

            """,

            (

                symbol,

                resolution,

            )

        )


        return cursor.fetchone()[0]


    # ---------------------------------
    # Freshness
    # ---------------------------------

    def latest_bar_time(
        self,
        symbol,
        resolution,
    ):
        """Newest bar open-time for a symbol/resolution, or None.

        `MAX(time)` walks the (symbol, resolution, time) primary key, so
        this is an index probe rather than a scan -- which is the point.
        `count()` answers the same question the expensive way: it calls
        `load()`, materialising every row. A boot check that did that
        for six symbols would read ~900k rows.

        Returns None when the symbol has no rows at all, which is NOT
        the same as "fresh". Callers must treat None as unknown; see
        `_check_candle_freshness`.
        """

        cursor = self.connection.cursor()

        cursor.execute(
            """
            SELECT MAX(time)

            FROM candles

            WHERE symbol=?

            AND resolution=?
            """,
            (
                symbol,
                resolution,
            ),
        )

        row = cursor.fetchone()

        if not row or row[0] is None:
            return None

        return int(row[0])