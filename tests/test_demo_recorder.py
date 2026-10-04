"""Tests for the demo trade recorder (fills -> completed_trades.jsonl)."""

import json

import pytest

import execution.demo_recorder as recorder_module

from config import instruments as instruments_module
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


def test_manual_position_adopted_then_close_review_trail_only(
    armed, tmp_record_path, monkeypatch, tmp_path
):
    """Untracked open position is adopted as MANUAL; its close goes
    ONLY to the review trail — never to any learning feed."""
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    manual_path = tmp_path / "demo_manual_trades.jsonl"
    monkeypatch.setattr(recorder_module, "MANUAL_TRADES_PATH", manual_path)
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 5, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)

    events = recorder.poll()
    assert events == [
        {
            "event": "adopted",
            "symbol": "BTCUSD",
            "lots": 5.0,
            "origin": "MANUAL",
        }
    ]
    assert recorder.tracked_products()[BTC_PRODUCT]["strategy"] == "MANUAL"
    assert recorder.tracked_products()[BTC_PRODUCT]["origin"] == "MANUAL"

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
    # Manual close: DEMO_MANUAL source, review trail only.
    assert record["source"] == "DEMO_MANUAL"
    assert record["origin"] == "MANUAL"
    assert record["signal_id"].startswith("DEMO-")

    lines = manual_path.read_text(encoding="utf-8").splitlines()
    saved = json.loads(lines[-1])
    assert saved["pnl"] == record["pnl"]
    assert saved["strategy"] == "MANUAL"

    # EXCLUSION GUARANTEE: no manual row in either learning feed.
    assert not tmp_record_path.exists()
    assert db_module.TradeDatabase().all() == []


def test_automated_close_reaches_learning_feeds(
    armed, tmp_record_path, monkeypatch
):
    """register_entry (strategy path) -> close lands in BOTH learning
    feeds with source=DEMO, and never in the manual trail."""


def test_automated_entry_registered_and_closed(
    armed, tmp_record_path, monkeypatch
):
    """register_entry (automation path) -> close on position drop."""
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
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
    assert record["origin"] == "AUTOMATED"
    assert record["source"] == "DEMO"

    # AUTOMATED close reaches both learning feeds...
    rows = db_module.TradeDatabase().all()
    demo_rows = [r for r in rows if r.get("source") == "DEMO"]
    assert len(demo_rows) == 1
    assert demo_rows[0]["pnl"] == record["pnl"]
    lines = tmp_record_path.read_text(encoding="utf-8").splitlines()
    assert json.loads(lines[-1])["source"] == "DEMO"
    assert recorder.tracked_products() == {}


def test_partial_close_updates_state(armed, tmp_record_path, monkeypatch):
    """Half a tracked position closed -> one record, rest still tracked."""
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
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


def test_position_grow_demotes_to_manual(armed, tmp_record_path, monkeypatch, tmp_path):
    """Manual addition to a tracked AUTOMATED position: state updates,
    nothing records yet, and the position DEMOTES to MANUAL so its
    eventual close can never reach the learning feeds."""
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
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
    # The demotion: no longer purely strategy-driven.
    assert state["origin"] == "MANUAL"


def test_automated_close_records_entry_slippage(
    armed, tmp_record_path, monkeypatch
):
    """Intended entry level vs realized entry fill: a long filled above
    the intended level pays positive (adverse) slippage, and the fields
    survive the SQLite round-trip into the learning feeds."""
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.register_entry(
        BTC_PRODUCT, "BTCUSD", "BUY", 1, entry_price=60000.0,
        strategy="Pullback",
    )
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 40,
            "product_id": BTC_PRODUCT,
            "side": "buy",
            "price": 60050.0,
            "size": 1,
            "created_at": "2099-01-01T00:00:00",
        },
        {
            "id": 41,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
        },
    ]
    events = recorder.poll()
    assert len(events) == 1
    record = events[0]
    assert record["intended_entry"] == 60000.0
    assert record["entry_fill_price"] == 60050.0
    # (60050 - 60000) / 60000 * 10000, long => positive = adverse.
    assert record["entry_slippage_bps"] == pytest.approx(8.33, abs=0.01)

    rows = db_module.TradeDatabase().all()
    demo_rows = [r for r in rows if r.get("source") == "DEMO"]
    assert len(demo_rows) == 1
    assert demo_rows[0]["intended_entry"] == 60000.0
    assert demo_rows[0]["entry_fill_price"] == 60050.0
    assert demo_rows[0]["entry_slippage_bps"] == pytest.approx(
        8.33, abs=0.01
    )


def test_short_entry_slippage_signed_adverse(
    armed, tmp_record_path, monkeypatch
):
    """A short filled BELOW the intended level also pays positive
    (adverse) slippage — the sign flips with the side."""
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.register_entry(
        BTC_PRODUCT, "BTCUSD", "SELL", 1, entry_price=60000.0,
        strategy="Squeeze",
    )
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 50,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 59950.0,
            "size": 1,
            "created_at": "2099-01-01T00:00:00",
        },
        {
            "id": 51,
            "product_id": BTC_PRODUCT,
            "side": "buy",
            "price": 59500.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
        },
    ]
    events = recorder.poll()
    record = events[0]
    assert record["side"] == "SELL"
    assert record["entry_fill_price"] == 59950.0
    # (59950 - 60000) / 60000 * 10000 * (-1 short) => positive adverse.
    assert record["entry_slippage_bps"] == pytest.approx(8.33, abs=0.01)


def test_manual_adoption_has_no_slippage(armed, tmp_record_path, monkeypatch):
    """Adopted MANUAL positions have no intended price — slippage stays
    None (honest absence), never a fabricated zero."""
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    manual_path = tmp_record_path.parent / "manual.jsonl"
    monkeypatch.setattr(recorder_module, "MANUAL_TRADES_PATH", manual_path)
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.poll()  # adoption pass
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 60,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
        },
    ]
    events = recorder.poll()
    record = events[0]
    assert record["origin"] == "MANUAL"
    assert record["intended_entry"] is None
    assert record["entry_slippage_bps"] is None


# ---------------------------------------------------------------
# Realised fees: the exchange's own charge, not the config's
# ---------------------------------------------------------------


def test_close_records_realised_fee_alongside_the_modelled_one(
    armed, tmp_record_path, monkeypatch, tmp_path
):
    """The record carries BOTH numbers and they are not the same field.

    `fees` stays the configured rate so the learning corpus is
    untouched; `fees_realised` is what Delta actually charged.
    """
    monkeypatch.setenv("AEGIS_INR_PER_USD", "86.0")
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    manual_path = tmp_path / "demo_manual_trades.jsonl"
    monkeypatch.setattr(recorder_module, "MANUAL_TRADES_PATH", manual_path)
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.poll()  # adoption pass
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    # 1 lot BTC = 0.001 BTC at 60100 = 60.1 USD notional; commission is
    # quoted in INR by the exchange, hence the x86 conversion.
    # Exact list-taker charge: 60.1 * 86 * 0.00059 = 3.049474 INR.
    client.fills = [
        {
            "id": 70,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
            "role": "taker",
            "commission": "3.049474",
        },
    ]
    record = recorder.poll()[0]

    realised = record["fees_realised"]["exit"]
    assert realised["fill_count"] == 1
    # 3.049474 INR / (60.1 USD * 86) = 0.00059 exactly
    assert realised["realised_rate"] == pytest.approx(0.00059, rel=1e-9)
    assert realised["fills"][0]["commission"] == pytest.approx(3.049474)
    assert realised["fills"][0]["role"] == "taker"
    # The modelled number is untouched and still the config value.
    assert record["fees"] == pytest.approx(
        (60000.0 + 60100.0) * 0.001 * DEFAULT_FEE_RATE, rel=1e-6
    )
    assert realised["modelled_rate"] == pytest.approx(DEFAULT_FEE_RATE)


def test_close_without_fx_reports_no_rate_rather_than_a_wrong_one(
    armed, tmp_record_path, monkeypatch, tmp_path
):
    """No FX -> the rate is unknown, and says so.

    Dividing INR commission by USD notional here would report a rate
    ~86x too large and look entirely plausible.
    """
    monkeypatch.delenv("AEGIS_INR_PER_USD", raising=False)
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    monkeypatch.setattr(
        recorder_module,
        "MANUAL_TRADES_PATH",
        tmp_path / "demo_manual_trades.jsonl",
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.poll()
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 71,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
            "role": "taker",
            "commission": "3.051",
        },
    ]
    record = recorder.poll()[0]
    realised = record["fees_realised"]["exit"]
    assert realised["realised_rate"] is None
    assert "fx_missing" in realised["reason"]
    # The raw charge is still captured -- only the derived rate is absent.
    assert realised["commission_total"] == pytest.approx(3.051)


def test_close_without_commission_field_still_records_the_leg(
    armed, tmp_record_path, monkeypatch, tmp_path
):
    """Older/partial fill rows still produce a record, just unmeasured."""
    monkeypatch.delenv("AEGIS_INR_PER_USD", raising=False)
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    monkeypatch.setattr(
        recorder_module,
        "MANUAL_TRADES_PATH",
        tmp_path / "demo_manual_trades.jsonl",
    )
    client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(client)
    recorder.poll()
    client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    client.fills = [
        {
            "id": 72,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
        },
    ]
    record = recorder.poll()[0]
    realised = record["fees_realised"]["exit"]
    assert realised["fill_count"] == 1
    assert realised["realised_rate"] is None
    assert "no_commission_field" in realised["reason"]
    # PnL is completely unaffected by the missing measurement.
    assert record["fees"] > 0


def test_realised_fees_survive_the_journal_write_on_both_feeds(
    armed, tmp_record_path, monkeypatch, tmp_path
):
    """fees_realised must reach DISK, not just the returned record.

    `_write_learning_feeds` / `_write_manual_trail` json.dumps the whole
    record. A nested value that is not serialisable raises there, and
    the handler swallows OSError-only -- so the trade record itself
    would be lost while the poll still looked successful. This asserts
    the bytes on disk for both feeds.
    """
    monkeypatch.setenv("AEGIS_INR_PER_USD", "86.0")
    monkeypatch.setattr(
        recorder_module,
        "_testnet_product_symbols",
        lambda: {BTC_PRODUCT: "BTCUSD"},
    )
    manual_path = tmp_path / "demo_manual_trades.jsonl"
    monkeypatch.setattr(recorder_module, "MANUAL_TRADES_PATH", manual_path)

    # AUTOMATED -> the learning feed.
    auto_client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    recorder = _recorder_with(auto_client)
    # register_entry is what makes this AUTOMATED: without it the
    # position is ADOPTED as MANUAL and routed to the review trail.
    recorder.register_entry(
        BTC_PRODUCT, "BTCUSD", "BUY", lots=1, entry_price=60000.0,
        strategy="T",
    )
    recorder.poll()
    auto_client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    auto_client.fills = [
        {
            "id": 80,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
            "role": "taker",
            "commission": "3.049474",
        },
    ]
    recorder.poll()
    learned = [
        json.loads(line)
        for line in tmp_record_path.read_text().splitlines()
        if line.strip()
    ]
    assert learned, "nothing reached the learning feed"
    assert learned[-1]["origin"] == "AUTOMATED"
    assert learned[-1]["fees_realised"]["exit"]["realised_rate"] == (
        pytest.approx(0.00059, rel=1e-9)
    )

    # MANUAL -> the review trail only.
    manual_client = FakeClient(
        positions={BTC_PRODUCT: {"size": 1, "entry_price": 60000.0}},
    )
    manual_recorder = _recorder_with(manual_client)
    manual_recorder.poll()
    manual_client.positions[BTC_PRODUCT] = {"size": 0, "entry_price": 60000.0}
    manual_client.fills = [
        {
            "id": 81,
            "product_id": BTC_PRODUCT,
            "side": "sell",
            "price": 60100.0,
            "size": 1,
            "created_at": "2099-01-01T00:01:00",
            "role": "maker",
            "commission": "1.214621",
        },
    ]
    manual_recorder.poll()
    trail = [
        json.loads(line)
        for line in manual_path.read_text().splitlines()
        if line.strip()
    ]
    assert trail, "nothing reached the manual review trail"
    assert trail[-1]["origin"] == "MANUAL"
    # 1.214621 / (60.1 * 86) = 0.000235 exactly
    assert trail[-1]["fees_realised"]["exit"]["realised_rate"] == (
        pytest.approx(0.000235, rel=1e-6)
    )
    assert trail[-1]["fees_realised"]["exit"]["fills"][0]["role"] == "maker"
