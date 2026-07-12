from exchange.client import ExchangeClient

c = ExchangeClient()

products = c.public_get("/v2/products")["result"]

for p in products:
    if p["symbol"] == "BTCUSD":
        print("BTCUSD:", p["id"])

    if p["symbol"] == "BTCUSDT":
        print("BTCUSDT:", p["id"])