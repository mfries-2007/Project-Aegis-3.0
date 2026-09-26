"""
Historical Candle Service
"""

from __future__ import annotations

import json
import threading
from pathlib import Path

from core.paths import DATA_DIR

from storage.database.candle_database import CandleDatabase
from exchange.market import MarketService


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

        print(
            "CANDLE REQUEST:",
            symbol,
            resolution,
        )


        candles = self.market.candles(
            symbol,
            resolution,
            start,
            end,
        )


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


        # Primary storage
        # Database

        self.database.save_many(
            symbol,
            resolution,
            candles,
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