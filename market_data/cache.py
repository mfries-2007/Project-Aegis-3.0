"""
AEGIS Market Data Cache

Central in-memory data store for all market data.

Every market data service writes here.
Every engine reads from here.
"""

from __future__ import annotations

from copy import deepcopy
from threading import Lock
from typing import Any


class MarketDataCache:
    """
    Thread-safe in-memory cache.

    This is the single source of truth for
    all live market data inside AEGIS.
    """

    def __init__(self) -> None:

        self._lock = Lock()

        self._data: dict[str, Any] = {
            "symbols": {}
        }

    # ---------------------------------------------------------
    # Symbol management
    # ---------------------------------------------------------

    def ensure_symbol(self, symbol: str) -> None:

        with self._lock:

            if symbol not in self._data["symbols"]:

                self._data["symbols"][symbol] = {
                    "ticker": None,
                    "candles": {},
                    "orderbook": None,
                    "recent_trades": [],
                    "funding": None,
                    "open_interest": None,
                    "last_update": None,
                }

    # ---------------------------------------------------------
    # Generic write
    # ---------------------------------------------------------

    def set(
        self,
        symbol: str,
        key: str,
        value: Any,
    ) -> None:

        self.ensure_symbol(symbol)

        with self._lock:

            self._data["symbols"][symbol][key] = value

    # ---------------------------------------------------------
    # Generic read
    # ---------------------------------------------------------

    def get(
        self,
        symbol: str,
        key: str,
        default: Any = None,
    ) -> Any:

        self.ensure_symbol(symbol)

        with self._lock:

            return deepcopy(
                self._data["symbols"][symbol].get(
                    key,
                    default,
                )
            )

    # ---------------------------------------------------------
    # Candle helpers
    # ---------------------------------------------------------

    def set_candles(
        self,
        symbol: str,
        timeframe: str,
        candles: list,
    ) -> None:

        self.ensure_symbol(symbol)

        with self._lock:

            self._data["symbols"][symbol]["candles"][timeframe] = candles

    def get_candles(
        self,
        symbol: str,
        timeframe: str,
    ) -> list:

        self.ensure_symbol(symbol)

        with self._lock:

            return deepcopy(
                self._data["symbols"][symbol]["candles"].get(
                    timeframe,
                    [],
                )
            )

    # ---------------------------------------------------------
    # Snapshot
    # ---------------------------------------------------------

    def snapshot(self) -> dict:

        with self._lock:

            return deepcopy(self._data)

    # ---------------------------------------------------------
    # Clear
    # ---------------------------------------------------------

    def clear(self) -> None:

        with self._lock:

            self._data = {
                "symbols": {}
            }