"""
Account Wrapper
"""

from __future__ import annotations

from exchange.client import ExchangeClient


class AccountService:

    def __init__(self):

        self.client = ExchangeClient().sdk()

    def balances(self):

        return self.client.get_balances()

    def positions(self):

        return self.client.get_positions()

    def orders(self):

        return self.client.get_live_orders()

    def fills(self):

        return self.client.get_fills()