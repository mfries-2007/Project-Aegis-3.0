from exchange.client import ExchangeClient

c = ExchangeClient()

products = c.public_get("/v2/products")

products = products.get("result", products)

for p in products:
    symbol = str(p.get("symbol", ""))

    if "BTC" in symbol:
        print(
            p["id"],
            p["symbol"],
            p.get("contract_type"),
        )
        