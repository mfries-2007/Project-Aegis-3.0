"""Tests for the live risk-gate state readers (read-only)."""

from execution.live_state import (
    _cluster_positions,
    _wallet_available_balance,
    open_positions_reader,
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
    # Direction survives normalisation, taken from the sign where the row
    # has no usable side: SOL is -5, i.e. a short. Without this a consumer
    # of the normalised dict has no way to close the right way.
    assert btc["side"] == "BUY"
    assert normalized[1]["side"] == "SELL"


class _StubClient:
    """A signed-client stand-in that records paths and answers one shape."""

    def __init__(self, responder):
        self._responder = responder
        self.paths = []

    def get(self, path, params=None):
        self.paths.append(path)
        return self._responder(path, params)


def test_open_positions_reader_uses_the_endpoint_the_venue_accepts():
    """The bare `/v2/positions` this reader used is REFUSED by Delta with
    `400 bad_schema ("one out of product_id or underlying_asset_symbol is
    required")`, measured on testnet 2026-10-16 -- so the reader raised and
    the gate never saw a position. `/v2/positions/margined` answers with
    every open position in ONE round trip, which is also the budget the
    order path is held to.
    """

    def responder(path, params):
        if path == "/v2/positions":
            raise RuntimeError("Delta Exchange HTTP 400: bad_schema")
        return {
            "success": True,
            "result": [
                {"product_symbol": "ETHUSD", "size": 1,
                 "entry_price": "2672.25"},
            ],
        }

    client = _StubClient(responder)
    rows = open_positions_reader(client)()

    assert client.paths == ["/v2/positions/margined"], client.paths
    assert [row["symbol"] for row in rows] == ["ETHUSD"]
    assert rows[0]["quantity"] == 1.0
    assert rows[0]["notional"] == 2672.25


def test_open_positions_reader_returns_none_when_the_read_fails():
    """The documented contract is None, not an exception: the gate keeps
    its last known list on None, while a raise would propagate into
    whatever asked for the order."""

    def responder(path, params):
        raise RuntimeError("Delta Exchange HTTP 400: bad_schema")

    assert open_positions_reader(_StubClient(responder))() is None


def test_open_positions_reader_treats_no_result_key_as_no_data():
    """A payload with no `result` said nothing. None keeps the gate's last
    known list; an empty list would tell it the account is flat."""
    client = _StubClient(lambda path, params: {"success": True})
    assert open_positions_reader(client)() is None


def test_open_positions_reader_honours_an_empty_result_as_flat():
    """`result: []` IS the venue saying flat, and flat must stay readable:
    a close has to be possible on a flat account."""
    client = _StubClient(lambda path, params: {"result": []})
    assert open_positions_reader(client)() == []


def test_open_positions_reader_accepts_a_single_dict_result():
    """A per-product query answers with one dict, not a list. Normalising
    it here stops the same shape bug from returning through that door."""
    client = _StubClient(
        lambda path, params: {"result": {"product_symbol": "XRPUSD",
                                         "size": -1, "entry_price": "1.409"}}
    )
    rows = open_positions_reader(client)()
    assert [row["symbol"] for row in rows] == ["XRPUSD"]
    assert rows[0]["quantity"] == 1.0

