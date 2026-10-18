from exchange.client import ExchangeClient
from exchange.endpoints import BALANCES


def main():
    client = ExchangeClient()

    try:
        data = client.get(BALANCES)
        print(data)

    except Exception as e:
        print(e)


if __name__ == "__main__":
    main()
