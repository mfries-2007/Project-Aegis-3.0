import pytest

from exchange.client import ExchangeClient


def test_client_requires_credentials(monkeypatch):
    client = ExchangeClient()
    client.api_key = ""
    client.api_secret = ""
    with pytest.raises(RuntimeError, match="credentials are missing"):
        client._headers("GET", "/v2/wallet/balances")


def test_delta_india_api_endpoint_is_used():
    client = ExchangeClient()
    assert client.base_url == "https://api.india.delta.exchange"
