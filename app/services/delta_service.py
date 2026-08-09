"""
Delta Service
"""

from exchange.client import ExchangeClient
from market_data.product_mapper import ProductMapper
from app.services.symbol_service import symbol_service

from exchange.endpoints import (
    BALANCES,
    POSITIONS,
    PRODUCTS,
)


class DeltaService:
    def __init__(self):

        self.client = ExchangeClient()

        self.products = None

    def get_wallet(self):

        response = self.client.get(
            BALANCES,
        )

        wallets = response.get("result", [])

        for wallet in wallets:

            if wallet["asset_symbol"] == "USD":
                return wallet

        return {}

    def get_positions(self, symbol=None):

        symbol = symbol or symbol_service.current()

        if self.products is None:
            self.products = ProductMapper()

        product_id = self.products.product_id(symbol)

        if product_id is None:
            raise ValueError(f"No exchange product ID found for {symbol}.")

        response = self.client.get(
            POSITIONS,
            params={
                "product_id": product_id,
            },
        )

        return response.get("result", {})

    def get_products(self):

        return self.client.public_get(
            PRODUCTS,
        )
