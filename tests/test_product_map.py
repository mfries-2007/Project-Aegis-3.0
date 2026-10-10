"""Both product-id maps must cover the FULL approved roster.

The defect this pins (found twice, 2026-10-10 testnet and 2026-10-11
prod): each static map originally carried only BTC/ETH, so every other
roster symbol — including XRPUSD, the only instrument this account can
trade — died at _product_id() before reaching the wire. A map that is
quietly partial is worse than no map, because resolution failure
surfaces as an execution-time error on the one order that mattered.
"""

from config.constants import DEFAULT_SYMBOLS
from execution.order_manager import PRODUCT_IDS, TESTNET_PRODUCT_IDS


def test_live_map_covers_full_roster():
    missing = set(DEFAULT_SYMBOLS) - set(PRODUCT_IDS)
    assert not missing, f"live product map missing roster symbols: {missing}"


def test_testnet_map_covers_full_roster():
    missing = set(DEFAULT_SYMBOLS) - set(TESTNET_PRODUCT_IDS)
    assert not missing, f"testnet product map missing: {missing}"


def test_ids_are_distinct_per_map():
    """Two symbols sharing an id would route one instrument's order
    onto the other's book."""
    for name, mapping in (
        ("live", PRODUCT_IDS),
        ("testnet", TESTNET_PRODUCT_IDS),
    ):
        ids = list(mapping.values())
        assert len(ids) == len(set(ids)), f"{name} map has duplicate ids"


def test_live_and_testnet_universes_are_separate():
    """Same symbol, different venue, different id — the whole reason
    the testnet map is fetched rather than shared with prod."""
    shared = {
        symbol
        for symbol in DEFAULT_SYMBOLS
        if PRODUCT_IDS.get(symbol) == TESTNET_PRODUCT_IDS.get(symbol)
    }
    assert not shared, f"ids coincided across venues: {shared}"
