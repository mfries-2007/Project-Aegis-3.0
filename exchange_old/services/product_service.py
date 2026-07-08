"""
Product Service
"""

from exchange.rest_client import RestClient


class ProductService:

    def __init__(self):

        self.client = RestClient()

    def products(self):

        return self.client.get("/v2/products")