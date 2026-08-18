"""
AEGIS Trade Database
"""

from __future__ import annotations

import json
from pathlib import Path


class TradeDatabase:

    def __init__(self):

        self.base_dir = Path("data") / "trades"

        self.base_dir.mkdir(
            parents=True,
            exist_ok=True,
        )

    def _file(
        self,
        symbol: str,
        mode: str,
    ) -> Path:

        return (
            self.base_dir
            / f"{symbol}_{mode.lower()}_trades.json"
        )

    def save(
        self,
        trade: dict,
    ):

        symbol = trade.get(
            "symbol",
            "UNKNOWN",
        )

        mode = trade.get(
            "mode",
            "SCALP",
        )

        path = self._file(
            symbol,
            mode,
        )

        trades = self.load(
            symbol,
            mode,
        )

        trade_id = trade.get(
            "trade_id"
        )

        if trade_id is None:

            trade_id = (
                f"{symbol}-"
                f"{mode}-"
                f"{trade.get('opened_at', 0)}"
            )

            trade["trade_id"] = trade_id

        replaced = False

        for index, existing in enumerate(
            trades
        ):

            if (
                existing.get("trade_id")
                == trade_id
            ):

                trades[index] = trade

                replaced = True

                break

        if not replaced:

            trades.append(trade)

        path.write_text(
            json.dumps(
                trades,
                indent=2,
            ),
            encoding="utf-8",
        )

        return trade

    def load(
        self,
        symbol: str,
        mode: str,
    ):

        path = self._file(
            symbol,
            mode,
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

    def all(
        self,
    ):

        trades = []

        for symbol in (
            "BTCUSD",
            "ETHUSD",
        ):

            for mode in (
                "SCALP",
                "SWING",
            ):

                trades.extend(
                    self.load(
                        symbol,
                        mode,
                    )
                )

        return trades

    def count(
        self,
        symbol: str,
        mode: str,
    ):

        return len(
            self.load(
                symbol,
                mode,
            )
        )

    def clear(
        self,
        symbol: str,
        mode: str,
    ):

        path = self._file(
            symbol,
            mode,
        )

        if path.exists():

            path.unlink()