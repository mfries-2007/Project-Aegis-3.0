from exchange.client import ExchangeClient
import requests

c = ExchangeClient()

try:
    print(
        c.get(
            "/v2/positions",
            params={
                "product_id": 27,
            },
        )
    )
except requests.HTTPError as e:
    print("STATUS:", e.response.status_code)
    print("BODY:", e.response.text)