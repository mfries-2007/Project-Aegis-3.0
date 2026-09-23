import pytest

from app.services.delta_service import DeltaService
from exchange.endpoints import BALANCES as BALANCES_PATH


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


def test_wallet_reads_demo_account_in_demo_mode(monkeypatch):
    """DEMO mode must read the testnet wallet, not the live one.

    Regression: get_wallet() used self.client unconditionally, so in
    DEMO mode the portfolio panel showed live balance/PnL (or raised on
    live 401) while positions came from the demo account.
    """
    import app.services.delta_service as module

    class FakeDemoClient:
        def __init__(self):
            self.calls = []

        def get(self, path, params=None):
            self.calls.append(path)
            return {"result": [{"asset_symbol": "USD", "balance": "77.0"}]}

    demo_client = FakeDemoClient()

    class FakeDemoService:
        def is_enabled(self):
            return True

        def testnet_client(self):
            return demo_client

    fake_demo = FakeDemoService()
    monkeypatch.setattr(
        "app.services.demo_trading_service.demo_trading_service",
        fake_demo,
    )
    service = module.DeltaService()
    assert service.get_wallet()["balance"] == "77.0"
    assert demo_client.calls == [BALANCES_PATH]


def test_wallet_falls_back_to_live_when_demo_disabled(monkeypatch):
    import app.services.delta_service as module

    class FakeDemoService:
        def is_enabled(self):
            return False

    monkeypatch.setattr(
        "app.services.demo_trading_service.demo_trading_service",
        FakeDemoService(),
    )
    service = module.DeltaService()
    service.client = FakeClient({
        "result": [{"asset_symbol": "USDT", "balance": "5.0"}]
    })
    assert service.get_wallet()["balance"] == "5.0"
