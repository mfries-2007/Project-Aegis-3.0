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

        try:
            product_id = self.mapper.product_id(symbol)

            if product_id is None:
                return None

            return self.market.orderbook(product_id)

        except Exception as e:
            print("OrderBookService:", e)
            return None