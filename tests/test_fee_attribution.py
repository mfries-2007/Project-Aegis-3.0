"""Fills are attributed to the product that produced them.

The venue IGNORES the `product_id` query parameter on `/v2/fills`.
Measured 2026-10-16: three different product ids returned the SAME ten
rows -- same fill ids, prices belonging to BTC/SOL/DOGE. A reader that
trusts the server filter therefore bills one product's commission to
another product's journal entry, and the "measured" fee tier becomes a
blend of whatever the account traded.

This drives that shape through the real capture path: a stub client that
answers the same rows whatever it is asked, the way the venue does.
"""

import pytest

from execution.order_manager import OrderManager
from execution.safety import ExecutionSafety

BTC = 84
ETH = 1699
XRP = 93723


def _venue_rows():
    """What the venue actually returns for ANY product_id."""
    return [
        {"id": "f-btc", "product_id": BTC, "side": "buy", "size": "1",
         "price": "60000", "commission": "10"},
        {"id": "f-eth", "product_id": ETH, "side": "sell", "size": "2",
         "price": "2600", "commission": "20"},
        {"id": "f-xrp", "product_id": XRP, "side": "buy", "size": "10",
         "price": "1.40", "commission": "1.5"},
        # A row with no product_id: real Delta rows carry one, but if a
        # shape ever omits it the fill is unattributable and must be
        # dropped rather than billed to whoever asked.
        {"id": "f-noid", "side": "buy", "size": "1", "price": "1",
         "commission": "9"},
    ]


class IgnoringFilterClient:
    """Answers the same fills regardless of `product_id`, like the venue."""

    def __init__(self):
        self.seen_params = []

    def get(self, path, params=None):
        self.seen_params.append((path, params))
        return {"success": True, "result": _venue_rows()}


@pytest.fixture()
def manager(tmp_path, monkeypatch):
    monkeypatch.setenv("AEGIS_EXEC_ENV", "testnet")
    monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
    monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
    monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
    import execution.order_manager as om

    om._product_ids_cache["testnet"] = dict(om.TESTNET_PRODUCT_IDS)
    safety = ExecutionSafety(component="fee-attribution-tests")
    safety.arm("fee attribution test")
    return OrderManager(safety, env="testnet", client=IgnoringFilterClient())


def test_capture_bills_only_the_fills_of_the_product_it_asked_for(manager, monkeypatch):
    """XRPUSD's capture must not include the BTC or ETH commission."""
    import execution.realised_fees as rf

    billed = {}

    def fake_capture(rows, symbol, lot_size, leg, provenance=None):
        billed[symbol] = rows
        return {"symbol": symbol, "legs": {leg: {}}}

    monkeypatch.setattr(rf, "capture", fake_capture)

    manager.capture_filled_order_fees("XRPUSD")

    ids = [row["id"] for row in billed["XRPUSD"]]
    assert ids == ["f-xrp"], ids


def test_the_product_id_is_still_sent_even_though_it_is_ignored(manager):
    """Sending it costs nothing and is right if the venue starts honouring
    it again; the correctness comes from the local filter either way."""
    manager.capture_filled_order_fees("ETHUSD")
    path, params = manager.client.seen_params[-1]
    assert path == "/v2/fills"
    assert params == {"product_id": ETH}


def test_a_different_product_bills_a_different_fill(manager, monkeypatch):
    import execution.realised_fees as rf

    billed = {}

    def fake_capture(rows, symbol, lot_size, leg, provenance=None):
        billed[symbol] = rows
        return {"symbol": symbol, "legs": {leg: {}}}

    monkeypatch.setattr(rf, "capture", fake_capture)

    manager.capture_filled_order_fees("BTCUSD")
    manager.capture_filled_order_fees("ETHUSD")

    assert [r["id"] for r in billed["BTCUSD"]] == ["f-btc"]
    assert [r["id"] for r in billed["ETHUSD"]] == ["f-eth"]


def test_the_helper_drops_rows_without_a_product_id():
    from execution.realised_fees import fills_for_product

    rows = _venue_rows()
    kept = fills_for_product(rows, XRP)
    assert [r["id"] for r in kept] == ["f-xrp"]
    assert fills_for_product(rows, 123456) == []
