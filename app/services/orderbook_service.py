"""
Desktop OrderBook Service
"""

from exchange.market import MarketService
from market_data.product_mapper import ProductMapper


class OrderBookService:

    def __init__(self):

        self.market = MarketService()

        self.mapper = ProductMapper()

    def get(self, symbol="BTCUSDT"):

        product_id = self.mapper.product_id(symbol)

        return self.market.client.get_l2_orderbook(
            product_id
        )