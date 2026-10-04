"""A trailed/break-even stop is a LOCKED PROFIT, not invalid geometry.

2026-10-02 incident. The live paper book held an open BTCUSD BUY at
entry 86,391.50 whose stop had been trailed to 86,728.81 — above entry,
correctly locking +0.3373 of profit. On the next restart
``PaperTradingEngine._recover()`` raised:

    ValueError: BUY levels must satisfy stop_loss <= entry < take_profit

``PaperTradingService`` is a MODULE-LEVEL SINGLETON, so constructing it
raised at import time and took down everything importing it — four test
files failed at COLLECTION, and the app could not start at all.

Two things were wrong, and both are fixed:

1. ``PaperPosition.__post_init__`` demanded ``stop_loss <= entry`` for a
   BUY, making the trailing/break-even state the engine's own
   ``trail_stop()`` and ``move_break_even()`` write unrepresentable.
   The real invariant is that the stop stays on the reachable side of
   the target.
2. ``_recover()`` let one unrestorable record abort the whole book.
   Recovery reads state written by a previous build, so it is
   best-effort by nature; it now quarantines the record, names it on
   stderr, and loads the rest.
"""

import json

import pytest

from paper_trading.engine import PaperTradingEngine
from paper_trading.models import PaperPosition, TradeDirection
from paper_trading.storage import PaperTradeStorage


# -------------------------------------------------------------
# The model accepts a trailed position
# -------------------------------------------------------------

def _position(**overrides):
    kwargs = dict(
        symbol="BTCUSD",
        side=TradeDirection.BUY,
        quantity=0.001,
        entry_price=86391.5,
        stop_loss=86728.8096,
        take_profit=87635.5376,
        leverage=100.0,
    )
    kwargs.update(overrides)
    return PaperPosition(**kwargs)


def test_trailed_buy_stop_above_entry_is_valid():
    """A stop above entry locks profit; it must be representable."""
    position = _position()
    assert position.stop_loss > position.entry_price
    assert position.unrealized_pnl(position.stop_loss) > 0


def test_break_even_buy_stop_at_entry_is_valid():
    _position(stop_loss=86391.5)


def test_locked_profit_sell_stop_below_entry_is_valid():
    """A SELL's locked-profit stop sits BELOW entry (and below target)."""
    _position(
        side=TradeDirection.SELL,
        entry_price=86391.5,
        stop_loss=86000.0,   # below entry: profit locked
        take_profit=85000.0, # still below the stop: reachable
    )


@pytest.mark.parametrize(
    "overrides",
    [
        # A BUY stop at/above the target can never be reached.
        {"stop_loss": 89000.0},
        # A SELL stop at/below the target can never be reached.
        {"side": TradeDirection.SELL, "stop_loss": 86000.0,
         "take_profit": 87000.0},
    ],
)
def test_unreachable_stops_are_still_rejected(overrides):
    with pytest.raises(ValueError):
        _position(**overrides)


def test_basic_numeric_guards_survive():
    with pytest.raises(ValueError):
        _position(entry_price=0.0)
    with pytest.raises(ValueError):
        _position(quantity=0.0)
    with pytest.raises(ValueError):
        _position(take_profit=-1.0)


# -------------------------------------------------------------
# Recovery must not die on one bad record
# -------------------------------------------------------------

def _record(**overrides):
    record = {
        "symbol": "ETHUSD",
        "side": "SELL",
        "quantity": 0.1,
        "entry_price": 3000.0,
        "stop_loss": 3050.0,
        "take_profit": 2900.0,
        "leverage": 10.0,
        "status": "OPEN",
        "exits": [],
        "remaining_quantity": 0.1,
        "realized_pnl": 0.0,
        "fees": 0.0,
        "metadata": {},
        "id": "eth-open",
    }
    record.update(overrides)
    return record


def test_recovery_loads_a_trailed_position(tmp_path):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    storage.save(_record())
    engine = PaperTradingEngine(1_000, storage=storage)
    assert "ETHUSD" in engine.positions


def test_recovery_survives_an_unrestorable_record(tmp_path):
    """One bad record must not take down the whole book."""
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    storage.save(
        _record(symbol="BTCUSD", id="bad", side="BUY", entry_price=100.0,
                stop_loss=110.0, take_profit=105.0)
    )
    storage.save(_record(id="good"))

    # Must not raise.
    engine = PaperTradingEngine(1_000, storage=storage)
    assert "ETHUSD" in engine.positions, "the good record still loads"
    assert "BTCUSD" not in engine.positions


def test_recovery_skips_a_record_missing_required_fields(tmp_path):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    storage.save({"symbol": "SOLUSD", "status": "OPEN"})
    storage.save(_record(id="good"))
    engine = PaperTradingEngine(1_000, storage=storage)
    assert "ETHUSD" in engine.positions


def test_recovery_reports_the_skipped_record(tmp_path, capsys):
    """A silent skip would hide a real state problem."""
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    storage.save(
        _record(symbol="BTCUSD", id="bad", side="BUY", entry_price=100.0,
                stop_loss=110.0, take_profit=105.0)
    )
    PaperTradingEngine(1_000, storage=storage)
    assert "SKIPPED" in capsys.readouterr().out


# -------------------------------------------------------------
# End-to-end: trail a BUY into profit, then restart
# -------------------------------------------------------------

def test_trail_then_restart_keeps_the_position(tmp_path):
    """The exact live sequence: trail a BUY into profit, recover it."""
    path = tmp_path / "trades.jsonl"
    engine = PaperTradingEngine(1_000, storage=PaperTradeStorage(path))
    engine.open_position(
        symbol="BTCUSD",
        side="BUY",
        quantity=0.001,
        entry_price=86391.5,
        stop_loss=85976.8,
        take_profit=87635.5,
        leverage=100.0,
    )
    # Price runs; the trailing stop moves above entry.
    engine.trail_stop("BTCUSD", 86728.8)
    assert engine.positions["BTCUSD"].stop_loss > 86391.5

    # Restart from the persisted file — this is what crashed.
    restarted = PaperTradingEngine(1_000, storage=PaperTradeStorage(path))
    recovered = restarted.positions["BTCUSD"]
    assert recovered.stop_loss == pytest.approx(86728.8)
    assert recovered.stop_loss > recovered.entry_price


def test_persisted_json_is_a_valid_buy_with_a_stop_above_entry(tmp_path):
    path = tmp_path / "trades.jsonl"
    engine = PaperTradingEngine(1_000, storage=PaperTradeStorage(path))
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=0.001,
        entry_price=100.0, stop_loss=98.0, take_profit=110.0,
        leverage=10.0,
    )
    engine.trail_stop("BTCUSD", 105.0)
    record = json.loads(path.read_text(encoding="utf-8").splitlines()[-1])
    assert record["stop_loss"] == 105.0
    assert record["entry_price"] == 100.0
    assert record["stop_loss"] > record["entry_price"]
