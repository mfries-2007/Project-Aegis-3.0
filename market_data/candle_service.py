"""
Historical Candle Service
"""

from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time
from pathlib import Path

from core.paths import DATA_DIR

from storage.database.candle_database import CandleDatabase
from exchange.market import MarketService

logger = logging.getLogger("aegis.candles")

# A persist that loses the race for the SQLite write lock is retried.
# The holder always finishes; the loser does not have to give up.
#
# Every attempt costs the connection's busy_timeout (5 s) before it
# raises, so this is ~17 s worst case, on a daemon thread that was put
# off the hot path precisely so it could afford to wait. See this
# module's `save()` for why a plain log-and-move-on was not enough.
PERSIST_LOCK_RETRIES = 3
PERSIST_LOCK_BACKOFF_SECONDS = 0.75

# Candle width per resolution seconds — used to drop the forming bar.
_BAR_SECONDS = {
    "1m": 60,
    "5m": 300,
    "15m": 900,
    "30m": 1800,
    "1h": 3600,
}


class CandleService:

    BASE_DIR = DATA_DIR / "candles"

    def __init__(self):

        self.market = MarketService()

        self.database = CandleDatabase()

        self.BASE_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

    # ---------------------------------
    # JSON backup path
    # ---------------------------------

    def _file(
        self,
        symbol: str,
        resolution: str,
    ):

        symbol_dir = (
            self.BASE_DIR / symbol
        )

        symbol_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        return (
            symbol_dir
            / f"{resolution}.json"
        )


    # ---------------------------------
    # Fetch Historical Candles
    # ---------------------------------

    def history(
        self,
        symbol: str,
        resolution: str,
        start: int,
        end: int,
    ):

        # No print here (2026-11-12). This fired on EVERY call, including
        # the GUI timers, so a redirected stdout turned a repaint into a
        # synchronous write on the UI thread. It cost no information: the
        # scanner already logs which pair it analysed.


        candles = self.market.candles(
            symbol,
            resolution,
            start,
            end,
        )

        # Normalize the exchange boundary (2026-09-29, the no_side
        # drought root cause): Delta's /v2/history/candles returns rows
        # NEWEST-FIRST with the FORMING bucket first. Every consumer
        # indexes candles[-1] for "the latest completed bar", so the
        # un-normalized response made live analysis read a bar from
        # hours ago — strategies never saw the market the ledger
        # claimed to evaluate (0/63 conf>=70 live ticks vs a 53%
        # historical trigger rate). The DB path already sorts ASC
        # (candle_database ORDER BY time ASC) — live must match.
        if candles:
            candles = sorted(
                candles,
                key=lambda c: int(c.get("time") or 0),
            )
            # Drop the forming bucket: incomplete bars poison the entry
            # trigger (close beyond previous extreme WITH a completed
            # body) and the ATR. The bar-close gate in the scanner
            # reduces mid-bar ticks, but any request after the roll can
            # still carry one partial row.
            candles = [
                c for c in candles if int(c.get("time") or 0) + _BAR_SECONDS.get(resolution, 60) <= end
            ]

        if candles:

            # Persist OUTSIDE the tick's hot path (2026-09-26): a save
            # (SQLite 71 ms + JSON archive) on every GUI refresh doubled
            # the scanner's tick cost and stole CPU from concurrent
            # backtest rounds on the 8 GB laptop. Refreshes read the API
            # response directly; the writer thread persists in its own
            # time. A crashed session loses at most one refresh's rows —
            # the next refresh re-covers them.
            thread = threading.Thread(
                target=self.save,
                args=(symbol, resolution, candles),
                daemon=True,
                name=f"candle-persist-{symbol}-{resolution}",
            )
            thread.start()

        return candles



    # ---------------------------------
    # Save Candles
    # ---------------------------------

    def save(
        self,
        symbol: str,
        resolution: str,
        candles: list,
    ):

        if not candles:

            return

        # This runs on an unguarded daemon thread. An uncaught exception
        # (disk full, DB locked, a malformed row) kills the thread with
        # no traceback reaching the log, and because a fresh thread is
        # only spawned on the NEXT refresh, a writer that dies on a
        # transient fault can stay dead for a long time. Candle coverage
        # is the documented bottleneck for the whole evidence pipeline,
        # so a silently stopped archive is expensive. Log and move on:
        # the next refresh re-covers the rows.
        #
        # ...with one exception to "move on". A write-lock loss is the
        # ONE failure here that is transient and that the caller cannot
        # recover from: the backfill runs once and exits, so "the next
        # refresh" means the next hourly run an hour from now, and even
        # the scanner path only re-requests the last hour, so the batch
        # is lost rather than deferred. Measured 2026-10-14: 15 of 18
        # symbol/resolution pairs lost their whole batch this way while
        # `tools.xrp_nightly_sweep` held the lock, and the archive did
        # not advance at all.
        #
        # Only "locked" is retried. Disk-full, a malformed row and a
        # schema error are not transient, and retrying those converts a
        # clear one-line failure into a slow one that ends the same way.
        for attempt in range(1, PERSIST_LOCK_RETRIES + 1):
            try:
                self._save(symbol, resolution, candles)
                return
            except sqlite3.OperationalError as error:
                transient = "locked" in str(error).lower()
                if not transient or attempt == PERSIST_LOCK_RETRIES:
                    logger.warning(
                        "candle persist failed (%s %s) after %d attempt(s): %s",
                        symbol, resolution, attempt, error,
                    )
                    return
                logger.info(
                    "candle persist contended (%s %s), retry %d/%d: %s",
                    symbol, resolution, attempt, PERSIST_LOCK_RETRIES, error,
                )
                time.sleep(PERSIST_LOCK_BACKOFF_SECONDS * attempt)
            except Exception as error:  # noqa: BLE001 - never kill the writer
                logger.warning(
                    "candle persist failed (%s %s): %s",
                    symbol, resolution, error,
                )
                return

    def _save(
        self,
        symbol: str,
        resolution: str,
        candles: list,
    ):
        """The real persistence body; see save() for the guard."""


        # Primary storage
        # Database

        self.database.save_many(
            symbol,
            resolution,
            candles,
            wait=False,
        )


        # Secondary backup
        # JSON archive

        path = self._file(
            symbol,
            resolution,
        )


        existing = {}


        if path.exists():

            try:

                old = json.loads(
                    path.read_text(
                        encoding="utf-8"
                    )
                )


                existing = {
                    int(candle["time"]): candle
                    for candle in old
                }


            except (
                json.JSONDecodeError,
                OSError,
            ):

                existing = {}



        for candle in candles:

            existing[
                int(candle["time"])
            ] = candle



        ordered = sorted(

            existing.values(),

            key=lambda candle:
                int(candle["time"])

        )



        path.write_text(

            json.dumps(
                ordered,
                indent=2,
            ),

            encoding="utf-8"

        )



    # ---------------------------------
    # Load Historical Candles
    # ---------------------------------

    def load(

        self,

        symbol: str,

        resolution: str,

        start: int | None = None,

        end: int | None = None,

    ):


        candles = self.database.load(

            symbol,

            resolution,

            start,

            end,

        )


        return candles



    # ---------------------------------
    # Candle Count
    # ---------------------------------

    def count(

        self,

        symbol: str,

        resolution: str,

    ):


        candles = self.database.load(

            symbol,

            resolution,

        )


        return len(candles)