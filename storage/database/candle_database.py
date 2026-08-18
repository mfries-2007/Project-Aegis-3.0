"""
AEGIS Historical Candle Database
"""

import json
from pathlib import Path


class CandleDatabase:

    def __init__(self):

        self.base_dir = (
            Path("data") / "candles"
        )

        self.base_dir.mkdir(
            parents=True,
            exist_ok=True,
        )


    def _file(
        self,
        symbol,
        timeframe,
    ):

        symbol_dir = (
            self.base_dir / symbol
        )

        symbol_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

        return (
            symbol_dir
            / f"{timeframe}.json"
        )


    def _read(
        self,
        symbol,
        timeframe,
    ):

        path = self._file(
            symbol,
            timeframe,
        )

        if not path.exists():

            return []

        try:

            return json.loads(
                path.read_text(
                    encoding="utf-8"
                )
            )

        except (
            json.JSONDecodeError,
            OSError,
        ):

            return []


    def _write(
        self,
        symbol,
        timeframe,
        candles,
    ):

        path = self._file(
            symbol,
            timeframe,
        )

        path.write_text(
            json.dumps(
                candles,
                indent=2,
            ),
            encoding="utf-8",
        )


    def save(
        self,
        symbol,
        timeframe,
        candle,
    ):

        candles = self._read(
            symbol,
            timeframe,
        )

        timestamp = candle["time"]

        for index, existing in enumerate(candles):

            if existing["time"] == timestamp:

                candles[index] = candle

                self._write(
                    symbol,
                    timeframe,
                    candles,
                )

                return


        candles.append(candle)

        candles.sort(
            key=lambda item: item["time"]
        )

        self._write(
            symbol,
            timeframe,
            candles,
        )


    def save_many(
        self,
        symbol,
        timeframe,
        candles,
    ):

        if not candles:

            return

        existing = self._read(
            symbol,
            timeframe,
        )

        indexed = {
            candle["time"]: candle
            for candle in existing
        }

        for candle in candles:

            indexed[
                candle["time"]
            ] = candle

        result = sorted(
            indexed.values(),
            key=lambda item: item["time"],
        )

        self._write(
            symbol,
            timeframe,
            result,
        )


    def get(
        self,
        symbol,
        timeframe,
    ):

        return self._read(
            symbol,
            timeframe,
        )


    def count(
        self,
        symbol,
        timeframe,
    ):

        return len(
            self._read(
                symbol,
                timeframe,
            )
        )


    def latest(
        self,
        symbol,
        timeframe,
        limit=500,
    ):

        candles = self._read(
            symbol,
            timeframe,
        )

        return candles[-limit:]


    def clear(
        self,
        symbol,
        timeframe,
    ):

        path = self._file(
            symbol,
            timeframe,
        )

        if path.exists():

            path.unlink()