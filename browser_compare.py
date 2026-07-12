from exchange.client import ExchangeClient

c = ExchangeClient()

try:
    print(c.get("/v2/wallet/balances"))
except Exception as e:
    print(e)