from exchange.client import ExchangeClient
from exchange.endpoints import BALANCES

client = ExchangeClient()

try:
    data = client.get(BALANCES)
    print(data)

except Exception as e:
    print(e)