"""
Historical Candle Service
"""

from __future__ import annotations

from exchange.market import MarketService


class CandleService:

    def __init__(self):

        self.market = MarketService()

    def history(
        self,
        symbol: str,
        resolution: str,
        start: int,
        end: int,
    ):

        return self.market.client.get_candles(
            symbol,
            resolution,
            start,
            end,
        )