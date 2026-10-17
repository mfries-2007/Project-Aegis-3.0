"""The close path takes its side from the venue's signed size.

Measured on Delta testnet 2026-10-16: three open legs all reported
`size: +1`, every reduce-only close went out as BUY, and the venue
refused all three with `no_position_for_reduce_only` -- a long cannot be
reduced by buying. Two independent signals agreed the legs were longs:
each leg's entry/mark pair moved the way a long would, and the venue
refused the buy.

So the sign of `size` IS the direction, and it is the only field that
cannot disagree with the position. This file drives the real response
shapes through `OrderManager.close_position_market` -- a product-scoped
read that answers a single DICT with a STRING size and no side field --
and asserts the order the manager actually sends.
"""

import pytest

from execution.order_manager import OrderManager
from execution.safety import ExecutionSafety


class VenueTransport:
    """Stands in for the signed client; records the requests it sees."""

    def __init__(self, result):
        self.result = result
        self.gets = []
        self.posts = []

    def get(self, path, params=None):
        self.gets.append((path, params))
        return {"success": True, "result": self.result}

    def post(self, path, body=None):
        self.posts.append((path, body))
        return {"success": True, "result": {"id": 7, "state": "open"}}

    def _request(self, method, path, body=None):
        if method == "POST":
            return self.post(path, body)
        return self.get(path)


@pytest.fixture()
def venue(tmp_path, monkeypatch):
    """Build a manager whose only I/O is the transport returned with it."""

    def build(result):
        monkeypatch.setenv("AEGIS_EXEC_ENV", "testnet")
        monkeypatch.setenv("AEGIS_EXEC_ARMED", "1")
        monkeypatch.setenv("DELTA_TESTNET_API_KEY", "k")
        monkeypatch.setenv("DELTA_TESTNET_API_SECRET", "s")
        # Seed the product-id cache so no universe read happens.
        import execution.order_manager as om

        om._product_ids_cache["testnet"] = dict(om.TESTNET_PRODUCT_IDS)
        transport = VenueTransport(result)
        safety = ExecutionSafety(component="close-side-tests")
        safety.arm("close-side test")
        manager = OrderManager(safety, env="testnet", client=transport)

        from execution.risk_gate import RiskGate

        gate = RiskGate()
        gate.load_state_from_balance(lambda: 10_000.0)
        # Flat is the accurate account state here: these tests are about
        # the side a close is sent with, not about the aggregate caps.
        gate.attach_position_source(lambda: [])
        manager.attach_risk_gate(gate)
        return manager, transport

    return build


def test_a_long_with_no_side_field_closes_with_a_sell(venue):
    """`{"size": "1", "entry_price": ...}` is the shape the venue returns.

    The row carries no `side`, so anything that reads one sees nothing --
    and nothing must not become BUY.
    """
    manager, transport = venue({"size": "1", "entry_price": "1.40"})

    manager.close_position_market("XRPUSD")

    body = transport.posts[-1][1]
    assert body["side"] == "sell"
    assert body["reduce_only"] is True
    assert body["size"] == 1


def test_a_short_closes_with_a_buy(venue):
    manager, transport = venue({"size": "-3", "entry_price": "1.40"})

    manager.close_position_market("XRPUSD")

    body = transport.posts[-1][1]
    assert body["side"] == "buy"
    assert body["size"] == 3


def test_a_contradicting_side_field_cannot_flip_a_signed_position(venue):
    """The row's own `side` used to win over the sign.

    A long reported as +1 with a stale "sell" beside it then closed with
    a BUY -- exactly the order the venue refused. The sign is the
    position; the side string is an opinion, and the venue is the one
    that pays for the disagreement.
    """
    manager, transport = venue(
        {"size": 1, "side": "sell", "entry_price": "1.40"}
    )

    manager.close_position_market("XRPUSD")

    assert transport.posts[-1][1]["side"] == "sell"


def test_the_close_still_costs_one_venue_read(venue):
    """The sign costs nothing extra: one read, then the order."""
    manager, transport = venue({"size": "1", "entry_price": "1.40"})

    manager.close_position_market("XRPUSD")

    assert len(transport.gets) == 1, transport.gets


def test_direction_never_comes_from_the_row_side_string():
    """CI guard: the signed size is the only permitted direction source.

    `close_position_market` must not consult a row's `side` at all -- that
    preference is what sent BUY against three longs. The shared helper may
    fall back to the string only when the sign is unknown, so a
    contradicting string next to a signed size must lose. Scanned rather
    than trusted to review.
    """
    from pathlib import Path as _Path

    from execution.live_state import _position_side

    root = _Path(__file__).resolve().parents[1]
    src = (root / "execution" / "order_manager.py").read_text(encoding="utf-8")
    start = src.index("def close_position_market")
    end = src.index("def cancel_order")
    body = src[start:end]
    assert 'get("side")' not in body, (
        "close_position_market reads a position row's side string; the "
        "sign of size is the only field that cannot disagree with the book"
    )

    for size in (1, -1, 2.5, -2.5, 100):
        contradicting = {"side": "sell" if size > 0 else "buy"}
        expected = "BUY" if size > 0 else "SELL"
        assert _position_side(contradicting, size) == expected, size
