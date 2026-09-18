"""Tests for the demo trade recorder (fills -> completed_trades.jsonl)."""

import json

import pytest

import execution.demo_recorder as recorder_module
from execution.demo_recorder import DemoTradeRecorder
from config.constants import DEFAULT_FEE_RATE

BTC_PRODUCT = 84


class FakeClient:
    """Records .get calls; returns canned payloads per path."""

    def __init__(self, positions=None, fills=None):
        self.positions = positions or {}
        self.fills = fills or []
        self.calls = []

    def get(self, path, params=None):
        self.calls.append((path, params))
        if path == "/v2/positions":
            product_id = (params or {}).get("product_id")
            row = self.positions.get(product_id)
            if row is None:
                return {"result": []}
            return {"result": [dict(row)]}
        if path == "/v2/fills":
            return {"result": [dict(row) for row in self.fills]}
        return {"result": []}


@pytest.fixture
def armed(monkeypatch):
    monkeypatch.setattr(
        recorder_module.execution_safety_service, "is_armed", lambda: True
    )


@pytest.fixture
def disarmed(monkeypatch):
    monkeypatch.setattr(
        recorder_module.execution_safety_service, "is_armed", lambda: False
    )


import storage.database.trade_database as db_module

_ORIGINAL_DB_INIT = db_module.TradeDatabase.__init__


@pytest.fixture
def tmp_record_path(tmp_path, monkeypatch):
    path = tmp_path / "completed_trades.jsonl"
    monkeypatch.setattr(recorder_module, "COMPLETED_TRADES_PATH", path)

    # Redirect the SQLite feed too so tests never touch the real
    # trades table (this test file found out the hard way).
    def _temp_init(self, db_path=None):
        _ORIGINAL_DB_INIT(self, tmp_path / "test_aegis.db")

    monkeypatch.setattr(db_module.TradeDatabase, "__init__", _temp_init)
    return path


def _recorder_with(client):
    recorder = DemoTradeRecorder()
    recorder._client = lambda: client
    return recorder


def test_poll_noop_when_disarmed(disarmed):
    recorder = _recorder_with(FakeClient())
    assert recorder.poll() == []
    assert recorder.tracked_products() == {}


def test_manual_position_adopted_then_close_recorded(
    armed, tmp_record_path, monkeypatch
):
    """Untracked open position is adopted (manual trade), then its
    close lands in completed_trades.jsonl with corrected money math."""
    monkeypatch.setattr(
        recorder_module,
        "PRODUCT_SYMBOLS",
        {BTC_PRODUCT: "BTCUSD"},
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 5, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)

    events = recorder.poll()
    assert events == [
        {"event": "adopted", "symbol": "BTCUSD", "lots": 5.0}
    ]
    assert recorder.tracked_products()[BTC_PRODUCT]["strategy"] == "MANUAL"

    # Position fully closed at a higher price (long win).
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 11,
            "product_id": BTC_PRODUCT,
            "side": "buy",
            "price": 60000.0,
            "size": 5,
        },
        {
            "id": 12,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 5,
        },
    ]
    events = recorder.poll()
    assert len(events) == 1
    record = events[0]
    assert record["symbol"] == "BTCUSD"
    # side is the ENTRY direction in this feed: bought 60000, sold
    # 60100 -> long -> BUY (compute_correction: SELL means short).
    assert record["side"] == "BUY"
    assert record["quantity"] == 0.001 * 5  # 5 min-lots
    # Net PnL: (60100-60000) * 0.005 - fees at the project fee rate.
    expected_fees = (60000.0 + 60100.0) * 0.005 * DEFAULT_FEE_RATE
    assert record["fees"] == pytest.approx(expected_fees, rel=1e-6)
    assert record["pnl"] == pytest.approx(
        100.0 * 0.005 - expected_fees, rel=1e-6
    )
    assert record["result"] == "WIN"
    assert record["source"] == "DEMO"
    assert record["signal_id"].startswith("DEMO-")

    lines = tmp_record_path.read_text(encoding="utf-8").splitlines()
    saved = json.loads(lines[-1])
    assert saved["pnl"] == record["pnl"]
    assert saved["strategy"] == "MANUAL"

    # The SQLite feed (learning DB + Excel export source) carries the
    # close too, labeled DEMO so evidence stays separated.
    rows = db_module.TradeDatabase().all()
    demo_rows = [r for r in rows if r.get("source") == "DEMO"]
    assert len(demo_rows) == 1
    assert demo_rows[0]["source"] == "DEMO"
    assert demo_rows[0]["pnl"] == record["pnl"]


def test_automated_entry_registered_and_closed(
    armed, tmp_record_path, monkeypatch
):
    """register_entry (automation path) -> close on position drop."""
    monkeypatch.setattr(
        recorder_module,
        "PRODUCT_SYMBOLS",
        {BTC_PRODUCT: "BTCUSD"},
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.register_entry(
        BTC_PRODUCT, "BTCUSD", "BUY", 1, entry_price=60000.0,
        strategy="Pullback",
    )

    # Flat again: closed.
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 20,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 59800.0,
            "size": 1,
        },
    ]
    events = recorder.poll()
    assert len(events) == 1
    record = events[0]
    assert record["strategy"] == "Pullback"
    # Tracked side BUY (long) is authoritative; exit fill side is
    # irrelevant to the record's entry-direction field.
    assert record["side"] == "BUY"
    assert record["result"] == "LOSS"
    # 200 points down on 0.001 BTC, net of fees.
    fees = (60000.0 + 59800.0) * 0.001 * DEFAULT_FEE_RATE
    assert record["pnl"] == pytest.approx(-0.2 - fees, rel=1e-6)
    assert recorder.tracked_products() == {}


def test_partial_close_updates_state(armed, tmp_record_path, monkeypatch):
    """Half a tracked position closed -> one record, rest still tracked."""
    monkeypatch.setattr(
        recorder_module,
        "PRODUCT_SYMBOLS",
        {BTC_PRODUCT: "BTCUSD"},
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 4, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.register_entry(
        BTC_PRODUCT, "BTCUSD", "BUY", 4, entry_price=60000.0,
        strategy="Squeeze",
    )

    client.positions[BTC_PRODUCT] = {"size": 2, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 30,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60200.0,
            "size": 2,
        },
    ]
    events = recorder.poll()
    assert len(events) == 1
    assert events[0]["quantity"] == 0.002
    state = recorder.tracked_products()[BTC_PRODUCT]
    assert state["lots"] == 2


def test_fill_prices_missing_skips_record(armed, tmp_record_path):
    """Close detected but no exit fills -> loud skip, no fabricated row."""
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.register_entry(
        BTC_PRODUCT, "BTCUSD", "BUY", 1, entry_price=60000.0
    )
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    assert recorder.poll() == []
    assert not tmp_record_path.exists()


def test_position_grow_updates_state_not_record(armed, monkeypatch):
    """Manual addition to our tracked position updates state, records
    nothing (only the eventual drop from the new size is a close)."""
    monkeypatch.setattr(
        recorder_module,
        "PRODUCT_SYMBOLS",
        {BTC_PRODUCT: "BTCUSD"},
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.register_entry(
        BTC_PRODUCT, "BTCUSD", "BUY", 1, entry_price=60000.0
    )
    client.positions[BTC_PRODUCT] = {"size": 3, "entry_price": 59950.0}
    assert recorder.poll() == []
    state = recorder.tracked_products()[BTC_PRODUCT]
    assert state["lots"] == 3
    assert state["entry_price"] == 59950.0
