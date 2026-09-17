"""
AEGIS Historical Candle Database
"""

from __future__ import annotations

import json
from pathlib import Path

from core.paths import DATA_DIR


class CandleDatabase:

    def __init__(self):

        self.base_dir = DATA_DIR / "candles"

        self.base_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

    def _file(
        self,
        symbol: str,
        timeframe: str,
    ):

        symbol = symbol.upper()

        return (
            self.base_dir
            / f"{symbol}_{timeframe}.jsonl"
        )

    def save(
        self,
        symbol: str,
        timeframe: str,
        candles: list,
    ):

        if not candles:
            return

        path = self._file(
            symbol,
            timeframe,
        )

        existing = {}

        if path.exists():

            with path.open(
                "r",
                encoding="utf-8",
            ) as file:

                for line in file:

                    line = line.strip()

                    if not line:
                        continue

                    candle = json.loads(line)

                    existing[
                        int(candle["time"])
                    ] = candle

        for candle in candles:

            existing[
                int(candle["time"])
            ] = candle

        ordered = sorted(
            existing.values(),
            key=lambda x: int(x["time"]),
        )

        with path.open(
            "w",
            encoding="utf-8",
        ) as file:

            for candle in ordered:

                file.write(
                    json.dumps(candle)
                    + "\n"
                )

    def load(
        self,
        symbol: str,
        timeframe: str,
    ):

        path = self._file(
            symbol,
            timeframe,
        )

        if not path.exists():
            return []

        candles = []

        with path.open(
            "r",
            encoding="utf-8",
        ) as file:

            for line in file:

                line = line.strip()

                if not line:
                    continue

                candles.append(
                    json.loads(line)
                )

        return sorted(
            candles,
            key=lambda x: int(x["time"]),
        )

    def count(
        self,
        symbol: str,
        timeframe: str,
    ):

        return len(
            self.load(
                symbol,
                timeframe,
            )
        )