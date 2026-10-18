"""
Market Service

Provides market data to the desktop application.
"""

from __future__ import annotations

import time

from market_data.candle_service import CandleService
from app.services.symbol_service import symbol_service


class MarketService:

    def __init__(self):

        self.candles = CandleService()
        self.symbol = symbol_service

    def latest_candles(

        self,

        symbol: str | None = None,

        resolution: str = "1m",

        minutes: int = 200,

    ):

        if symbol is None:

            symbol = self.symbol.current()

        end = int(time.time())

        start = end - (minutes * 60)

        data = self.candles.history(

            symbol=symbol,

            resolution=resolution,

            start=start,

            end=end,

        )

        return data or []

    def latest_price(

        self,

        symbol: str | None = None,

    ):

        candles = self.latest_candles(

            symbol=symbol,

        )

        if not candles:

            return None

        return candles[-1]["close"]
