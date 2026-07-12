from exchange.client import ExchangeClient

client = ExchangeClient().sdk()

try:
    print(client.get_balances(5))
except Exception as e:
    print(e)