"""
Delta Exchange API Endpoints
"""

BASE_URL = "https://api.india.delta.exchange"

# Public
PRODUCTS = "/v2/products"
TICKER = "/v2/tickers"
CANDLES = "/v2/history/candles"

# Private
BALANCES = "/v2/wallet/balances"
POSITIONS = "/v2/positions"
POSITIONS_MARGINED = "/v2/positions/margined"
ORDERS = "/v2/orders"