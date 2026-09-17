"""
JSON Candle Migration Tool
"""

import json
from pathlib import Path

from core.paths import DATA_DIR

from storage.database.candle_database import CandleDatabase


BASE = DATA_DIR / "candles"


def main():

    db = CandleDatabase()


    for symbol_dir in BASE.iterdir():

        if not symbol_dir.is_dir():
            continue


        symbol = symbol_dir.name


        for file in symbol_dir.glob("*.json"):


            resolution = file.stem


            print(
                "Migrating:",
                symbol,
                resolution
            )


            candles = json.loads(
                file.read_text(
                    encoding="utf-8"
                )
            )


            print(
                "Candles:",
                len(candles)
            )


            db.save_many(
                symbol,
                resolution,
                candles,
            )


    print(
        "\nMigration Complete"
    )



if __name__ == "__main__":

    main()