"""
Delta Service
"""

from exchange.client import ExchangeClient

from exchange.endpoints import (
    BALANCES,
    POSITIONS,
    PRODUCTS,
)


class DeltaService:

    BTC_PRODUCT_ID = 27

    def __init__(self):

        self.client = ExchangeClient()

    def get_wallet(self):

        response = self.client.get(
            BALANCES,
        )

        wallets = response.get("result", [])

        for wallet in wallets:

            if wallet["asset_symbol"] == "USD":
                return wallet

        return {}

    def get_positions(self):

        response = self.client.get(
            POSITIONS,
            params={
                "product_id": self.BTC_PRODUCT_ID,
            },
        )

        return response.get("result", {})

    def get_products(self):

        return self.client.public_get(
            PRODUCTS,
        )