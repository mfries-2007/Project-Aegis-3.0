"""
Account Service
"""

from exchange.rest_client import RestClient


class AccountService:

    def __init__(self):

        self.client = RestClient()

    def profile(self):

        return self.client.get("/v2/profile")

    def wallet(self):

        return self.client.get("/v2/wallet")

    def positions(self):

        return self.client.get("/v2/positions")