"""
Order Service
"""

from exchange.rest_client import RestClient


class OrderService:

    def __init__(self):

        self.client = RestClient()

    def open_orders(self):

        return self.client.get("/v2/orders")

    def trade_history(self):

        return self.client.get("/v2/fills")