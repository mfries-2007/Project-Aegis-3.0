"""Tests for the live risk-gate state refresher (read-only)."""

from execution.live_state import (
    _cluster_positions,
    _wallet_available_balance,
    refresh_state,
)
from execution.risk_gate import AccountStateProvider


class FakeClient:
    def __init__(self, wallets, positions, error=None):
        self._wallets = wallets
        self._positions = positions
        self._error = error
        self.calls = []

    def get(self, path, params=None):
        self.calls.append(path)
        if self._error:
            raise RuntimeError(self._error)
        if "balances" in path:
            return {"result": self._wallets}
        if "positions" in path:
            return {"result": self._positions}
        return {"result": []}


def test_wallet_parsing_prefers_usd_rows():
    wallets = [
        {"asset_symbol": "BTC", "available_balance": 0.5},
        {"asset_symbol": "USD", "available_balance": 1_234.56},
        {"asset_symbol": "INR", "asset_balance": 99_000},
    ]
    # INR is excluded from the majors sizing currency set by design;
    # USD row wins over BTC (crypto rows are collateral, not balance).
    assert _wallet_available_balance(wallets) == 1_234.56


def test_position_normalization():
    rows = [
        {
            "product_symbol": "BTCUSD",
            "size": 10,
            "side": "buy",
            "entry_price": 77_900.0,
        },
        {"product_symbol": "ETHUSD", "size": 0, "entry_price": 3_000},
        {"product_symbol": "SOLUSD", "size": -5, "entry_price": 100.0},
    ]
    normalized = _cluster_positions(rows)
    assert len(normalized) == 2
    btc = normalized[0]
    assert btc["symbol"] == "BTCUSD"
    assert btc["quantity"] == 10.0
    assert btc["notional"] == 10 * 77_900.0
    assert btc["in_cluster"] is True
    assert normalized[1]["in_cluster"] is False  # SOL is outside majors


def test_refresh_updates_provider():
    provider = AccountStateProvider(
        balance=0, peak_equity=0, daily_start_equity=0, current_equity=0
    )
    client = FakeClient(
        wallets=[{"asset_symbol": "USD", "available_balance": 5_000.0}],
        positions=[
            {"product_symbol": "BTCUSD", "size": 1, "entry_price": 77_900.0}
        ],
    )
    note = refresh_state(provider, client, journal=False)
    assert note.startswith("refreshed")
    assert provider.balance == 5_000.0
    assert provider.current_equity == 5_000.0
    assert provider.peak_equity == 5_000.0
    assert provider.open_positions[0]["symbol"] == "BTCUSD"
    assert client.calls == ["/v2/wallet/balances", "/v2/positions"]


def test_refresh_failure_leaves_provider_untouched():
    provider = AccountStateProvider(
        balance=1_000, peak_equity=1_000,
        daily_start_equity=1_000, current_equity=1_000,
    )
    client = FakeClient(None, None, error="socket down")
    note = refresh_state(provider, client, journal=False)
    assert "refresh failed" in note
    assert provider.balance == 1_000.0  # last good state preserved


def test_refresh_without_balance_reports_and_keeps_state():
    provider = AccountStateProvider(
        balance=700, peak_equity=700,
        daily_start_equity=700, current_equity=700,
    )
    client = FakeClient(wallets=[], positions=[])
    note = refresh_state(provider, client, journal=False)
    assert "no usable balance" in note
    assert provider.balance == 700.0
