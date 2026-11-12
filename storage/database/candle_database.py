"""
Candle Database
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

from core.paths import DATA_DIR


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


        self.connection = sqlite3.connect(
            self.DB_PATH,
            check_same_thread=False,
            # 2026-11-12: the default 5 s wait expired mid-checkpoint and the
            # persist thread logged "database is locked" -- 947 times in one
            # run -- which is why fetched candles never landed and the panels
            # painted stale bars. Waiting is correct here; the persist thread
            # is a daemon and nobody is blocked on it.
            timeout=30.0,
        )
        try:
            # Keep the -wal file bounded: a 750 MB WAL against a 205 MB database
            # makes every checkpoint a long write that other writers then time
            # out against. 64 MB is folded back on checkpoint instead.
            self.connection.execute("PRAGMA journal_size_limit=67108864")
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

    def save_many(
        self,
        symbol,
        resolution,
        candles,
    ):
        with self._write_lock:
            return self._save_many_locked(
                symbol,
                resolution,
                candles,
            )

    def _save_many_locked(
        self,
        symbol,
        resolution,
        candles,
    ):


        cursor = self.connection.cursor()



        for candle in candles:


            cursor.execute(

                """
                INSERT OR REPLACE INTO candles
                (
                    symbol,
                    resolution,
                    time,
                    open,
                    high,
                    low,
                    close,
                    volume
                )

                VALUES (?, ?, ?, ?, ?, ?, ?, ?)

                """,

                (

                    symbol,

                    resolution,

                    int(candle["time"]),

                    float(candle["open"]),

                    float(candle["high"]),

                    float(candle["low"]),

                    float(candle["close"]),

                    float(
                        candle.get(
                            "volume",
                            0
                        )
                    ),

                )

            )



        self.connection.commit()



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