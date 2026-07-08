"""
Market Feed

Downloads market information
and stores it inside the cache.
"""

from __future__ import annotations

import time

from market_data.candle_service import CandleService
from market_data.data_manager import DataManager
from market_data.orderbook_service import OrderBookService
from market_data.ticker_service import TickerService


class MarketFeed:

    def __init__(self):

        self.cache = DataManager()

        self.ticker = TickerService()

        self.orderbook = OrderBookService()

        self.candles = CandleService()

    def update_symbol(
        self,
        symbol: str,
        product_id: int,
    ):

        ticker = self.ticker.ticker(symbol)

        orderbook = self.orderbook.by_product_id(
            product_id
        )

        now = int(time.time())

        candles = self.candles.history(
            symbol,
            "1m",
            now - 3600,
            now,
        )

        self.cache.update_ticker(
            symbol,
            ticker,
        )

        self.cache.update_orderbook(
            symbol,
            orderbook,
        )

        self.cache.update_candles(
            symbol,
            "1m",
            candles,
        )

    def cache_snapshot(self):

        return self.cache.snapshot()