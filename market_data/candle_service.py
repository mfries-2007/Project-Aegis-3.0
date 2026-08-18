"""
Historical Candle Service
"""

from __future__ import annotations

import json
from pathlib import Path

from exchange.market import MarketService


class CandleService:

    BASE_DIR = Path("data") / "candles"

    def __init__(self):

        self.market = MarketService()

        self.BASE_DIR.mkdir(
            parents=True,
            exist_ok=True,
        )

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

            self.save(
                symbol,
                resolution,
                candles,
            )

        return candles

    def save(
        self,
        symbol: str,
        resolution: str,
        candles: list,
    ):

        if not candles:
            return

        path = self._file(
            symbol,
            resolution,
        )

        existing = {}

        if path.exists():

            try:

                existing = {
                    int(candle["time"]): candle
                    for candle in json.loads(
                        path.read_text(
                            encoding="utf-8"
                        )
                    )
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
            key=lambda candle: int(
                candle["time"]
            ),
        )

        path.write_text(
            json.dumps(
                ordered,
                indent=2,
            ),
            encoding="utf-8",
        )

    def load(
        self,
        symbol: str,
        resolution: str,
        start: int | None = None,
        end: int | None = None,
    ):

        path = self._file(
            symbol,
            resolution,
        )

        if not path.exists():
            return []

        try:

            candles = json.loads(
                path.read_text(
                    encoding="utf-8"
                )
            )

        except (
            json.JSONDecodeError,
            OSError,
        ):

            return []

        if start is not None:

            candles = [
                candle
                for candle in candles
                if int(candle["time"]) >= start
            ]

        if end is not None:

            candles = [
                candle
                for candle in candles
                if int(candle["time"]) <= end
            ]

        return candles

    def count(
        self,
        symbol: str,
        resolution: str,
    ):

        return len(
            self.load(
                symbol,
                resolution,
            )
        )