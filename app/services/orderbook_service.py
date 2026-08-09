"""
Desktop OrderBook Service
"""

from exchange.market import MarketService
from market_data.product_mapper import ProductMapper
from app.services.symbol_service import symbol_service


class OrderBookService:

    def __init__(self):

        self.market = MarketService()
        self.mapper = ProductMapper()

    def get(self, symbol=None):

        symbol = symbol or symbol_service.current()

        try:
            product_id = self.mapper.product_id(symbol)

            if product_id is None:
                return None

            return self.market.orderbook(product_id)

        except Exception as e:
            print("OrderBookService:", e)
            return None
