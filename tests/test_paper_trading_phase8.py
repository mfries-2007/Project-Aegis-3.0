"""Phase 8 acceptance tests: safety baseline for the paper-trading engine."""

import pytest

from paper_trading.engine import PaperTradingEngine
from paper_trading.models import PaperPosition
from paper_trading.replay import replay
from paper_trading.storage import PaperTradeStorage


def make_engine(tmp_path, initial_balance=1_000.0, fee_rate=0.0):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    return PaperTradingEngine(initial_balance, fee_rate=fee_rate, storage=storage)


def test_leverage_below_one_is_rejected():
    with pytest.raises(ValueError, match="leverage"):
        PaperPosition(
            symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
            stop_loss=95, take_profit=110, leverage=0.5,
        )


def test_entry_rejected_when_margin_exceeds_available(tmp_path):
    engine = make_engine(tmp_path, initial_balance=100.0)
    with pytest.raises(ValueError, match="insufficient available margin"):
        engine.open_position(
            symbol="BTCUSD", side="BUY", quantity=2, entry_price=100,
            stop_loss=95, take_profit=110, leverage=1,
        )
    assert not engine.positions


def test_leverage_allows_entry_and_reserves_correct_margin(tmp_path):
    engine = make_engine(tmp_path, initial_balance=100.0)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=2, entry_price=100,
        stop_loss=95, take_profit=110, leverage=2,
    )
    assert engine.available_margin() == pytest.approx(0.0)


def test_break_even_does_not_worsen_trailed_buy_stop(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
        stop_loss=95, take_profit=120,
    )
    engine.trail_stop("BTCUSD", 103)
    engine.move_break_even("BTCUSD")
    assert engine.positions["BTCUSD"].stop_loss == 103


def test_break_even_improves_stop_below_entry(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
        stop_loss=95, take_profit=120,
    )
    engine.move_break_even("BTCUSD")
    assert engine.positions["BTCUSD"].stop_loss == 100


def test_break_even_moves_sell_stop_to_entry(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="ETHUSD", side="SELL", quantity=1, entry_price=100,
        stop_loss=110, take_profit=90,
    )
    engine.move_break_even("ETHUSD")
    assert engine.positions["ETHUSD"].stop_loss == 100


def test_break_even_stop_covers_round_trip_fees(tmp_path):
    fee_rate = 0.00059
    engine = make_engine(tmp_path, fee_rate=fee_rate)
    position = engine.open_position(
        symbol="XRPUSD", side="BUY", quantity=216, entry_price=1.5234,
        stop_loss=1.51, take_profit=1.55, leverage=2,
    )

    engine.move_break_even("XRPUSD")
    stop = position.stop_loss
    gross = (stop - position.entry_price) * position.quantity
    fees = (position.entry_price + stop) * position.quantity * fee_rate
    assert stop > position.entry_price
    assert stop / 0.0001 == pytest.approx(round(stop / 0.0001))
    assert gross >= fees
    assert stop > 1.52489
    closed = engine.update_price("XRPUSD", 1.52489)
    assert closed is position
    assert position.status.value == "CLOSED"
    assert position.realized_pnl >= 0


def test_candidate_missing_field_is_rejected(tmp_path):
    engine = make_engine(tmp_path)
    candidate = {
        "execution_ready": True, "symbol": "BTCUSD", "side": "BUY",
        "entry": 100, "stop_loss": 95,
    }
    with pytest.raises(ValueError, match="missing"):
        engine.open_candidate(candidate, 1)


def test_candidate_invalid_side_is_rejected(tmp_path):
    engine = make_engine(tmp_path)
    candidate = {
        "execution_ready": True, "symbol": "BTCUSD", "side": "HOLD",
        "entry": 100, "stop_loss": 95, "take_profit": 110,
    }
    with pytest.raises(ValueError, match="BUY or SELL"):
        engine.open_candidate(candidate, 1)


def test_candidate_without_execution_ready_is_rejected(tmp_path):
    engine = make_engine(tmp_path)
    candidate = {
        "symbol": "BTCUSD", "side": "BUY", "entry": 100,
        "stop_loss": 95, "take_profit": 110,
    }
    with pytest.raises(ValueError, match="execution-ready"):
        engine.open_candidate(candidate, 1)


def test_replay_is_deterministic_across_runs(tmp_path):
    events = [
        {"symbol": "BTCUSD", "price": 102},
        {"symbol": "BTCUSD", "price": 104},
        {"symbol": "BTCUSD", "price": 111},
    ]

    def run(base):
        engine = make_engine(base)
        engine.open_position(
            symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
            stop_loss=95, take_profit=110,
        )
        replay(engine, events)
        return engine

    first = run(tmp_path / "a")
    second = run(tmp_path / "b")

    assert first.snapshot().balance == second.snapshot().balance == 1_010
    assert first.metrics() == second.metrics()
    assert first.metrics()["net_pnl"] == 10
    assert first.metrics()["trades"] == 1


def test_replay_stop_loss_first_when_both_levels_reachable(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
        stop_loss=95, take_profit=110,
    )
    closed = engine.update_price("BTCUSD", 94)
    assert closed.close_reason == "STOP_LOSS"
    assert closed.realized_pnl == -5


def test_available_margin_reflects_leverage_reservation(tmp_path):
    engine = make_engine(tmp_path, initial_balance=1_000.0)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=2, entry_price=100,
        stop_loss=95, take_profit=110, leverage=4,
    )
    assert engine.available_margin() == pytest.approx(950.0)