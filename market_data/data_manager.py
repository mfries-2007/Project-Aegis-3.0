"""
Central Market Data Manager
"""

from __future__ import annotations

from market_data.cache import MarketDataCache


class DataManager:

    def __init__(self):

        self.cache = MarketDataCache()

    def update(self, symbol: str, key: str, value):

        self.cache.set(symbol, key, value)

    def read(self, symbol: str, key: str):

        return self.cache.get(symbol, key)

    def update_ticker(
        self,
        symbol,
        ticker,
    ):

        self.update(
            symbol,
            "ticker",
            ticker,
        )

    def update_orderbook(
        self,
        symbol,
        orderbook,
    ):

        self.update(
            symbol,
            "orderbook",
            orderbook,
        )

    def update_candles(
        self,
        symbol,
        timeframe,
        candles,
    ):

        self.cache.set_candles(
            symbol,
            timeframe,
            candles,
        )

    def snapshot(self):

        return self.cache.snapshot()