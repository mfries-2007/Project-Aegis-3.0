from exchange.client import ExchangeClient


def test_exchange_client_initializes():
    client = ExchangeClient()

    assert client.base_url
    assert client.session is not None