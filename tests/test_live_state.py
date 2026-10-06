"""Tests for the live risk-gate state readers (read-only)."""

from execution.live_state import (
    _cluster_positions,
    _wallet_available_balance,
)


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
