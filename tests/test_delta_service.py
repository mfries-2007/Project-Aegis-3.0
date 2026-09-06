import pytest

from app.services.delta_service import DeltaService


class FakeClient:
    def __init__(self, response):
        self.response = response

    def get(self, path, params=None):
        return self.response


def test_wallet_accepts_usd_asset():
    service = DeltaService()
    service.client = FakeClient({
        "result": [{"asset_symbol": "USD", "balance": "12.5"}]
    })
    assert service.get_wallet()["balance"] == "12.5"


def test_wallet_accepts_nested_balance_response():
    service = DeltaService()
    service.client = FakeClient({
        "result": {"balances": [{"asset": "USDT", "balance": 25}]}
    })
    assert service.get_wallet()["asset"] == "USDT"


def test_wallet_surfaces_missing_supported_asset():
    service = DeltaService()
    service.client = FakeClient({
        "result": [{"asset_symbol": "BTC", "balance": 1}]
    })
    with pytest.raises(RuntimeError, match="no USD/USDT"):
        service.get_wallet()
