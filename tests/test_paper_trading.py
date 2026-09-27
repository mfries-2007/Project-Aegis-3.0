import json

import pytest

from paper_trading.engine import PaperTradingEngine
from paper_trading.storage import PaperTradeStorage


def test_strategy_efficiency_groups_by_strategy_and_session(tmp_path):
    """The efficiency tracker's aggregation: strategy x session closed
    stats, from the metadata the terminal stamps on opens. Storage is
    tmp_path-scoped — never the production paper store."""
    engine = PaperTradingEngine(
        initial_balance=10_000,
        fee_rate=0.0,
        storage=PaperTradeStorage(tmp_path / "trades.jsonl"),
    )

    def open_and_close(symbol, strategy, session, entry, exit_price):
        engine.open_position(
            symbol=symbol,
            side="BUY",
            quantity=1,
            entry_price=entry,
            stop_loss=entry * 0.99,
            take_profit=entry * 1.01,
            strategy=strategy,
            metadata={"session": session},
        )
        engine.close_position(symbol, exit_price, "TP")

    open_and_close("BTCUSD", "FVG", "SCALP", 100.0, 110.0)
    open_and_close("ETHUSD", "FVG", "SCALP", 100.0, 90.0)
    open_and_close("BTCUSD", "FVG", "SWING", 100.0, 105.0)
    open_and_close("ETHUSD", "MACD Momentum", "SWING", 100.0, 120.0)

    report = engine.strategy_efficiency()

    fvg = report["FVG"]
    assert fvg["total"]["trades"] == 3
    assert fvg["sessions"]["SCALP"]["trades"] == 2
    assert fvg["sessions"]["SCALP"]["net_pnl"] == pytest.approx(0.0)
    assert fvg["sessions"]["SWING"]["trades"] == 1
    assert fvg["sessions"]["SWING"]["net_pnl"] == pytest.approx(5.0)
    macd = report["MACD Momentum"]
    assert macd["sessions"]["SWING"]["win_rate"] == 100.0
    # A strategy with no session metadata falls into the default bucket.
    engine.open_position(
        symbol="SOLUSD",
        side="SELL",
        quantity=1,
        entry_price=100.0,
        stop_loss=101.0,
        take_profit=95.0,
        strategy="Range",
    )
    engine.close_position("SOLUSD", 98.0, "TP")
    report = engine.strategy_efficiency()
    assert report["Range"]["total"]["trades"] == 1
from paper_trading.models import TradeDirection
from paper_trading.storage import PaperTradeStorage


def make_engine(tmp_path, fee_rate=0.0):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    return PaperTradingEngine(1_000, fee_rate=fee_rate, storage=storage)


def test_buy_reaches_take_profit_and_records_metrics(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
        stop_loss=95, take_profit=110, leverage=1,
    )
    closed = engine.update_price("BTCUSD", 111)
    assert closed.status.value == "CLOSED"
    assert closed.close_reason == "TAKE_PROFIT"
    assert closed.realized_pnl == 10
    assert engine.snapshot().balance == 1_010
    assert engine.metrics()["win_rate"] == 100


def test_sell_stop_loss_and_fee_are_applied(tmp_path):
    # fee_rate=0.0 keeps toy prices deterministic; per-symbol exchange
    # fees are covered in test_instruments.py.
    engine = make_engine(tmp_path, fee_rate=0.001)
    engine.open_position(
        symbol="ETHUSD", side=TradeDirection.SELL, quantity=2,
        entry_price=100, stop_loss=105, take_profit=90,
    )
    closed = engine.update_price("ETHUSD", 106)
    assert closed.close_reason == "STOP_LOSS"
    # Exit fills at the stop level (105): gross = (100-105)*2 = -10;
    # round-trip fee = (100+105)*2*0.001 = 0.41.
    assert closed.realized_pnl == pytest.approx(-10.41)
    assert closed.fees == pytest.approx(0.41)


def test_partial_exit_break_even_and_trailing_stop(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=2, entry_price=100,
        stop_loss=95, take_profit=120,
    )
    position = engine.partial_exit("BTCUSD", 1, 105)
    assert position.remaining_quantity == 1
    engine.move_break_even("BTCUSD")
    engine.trail_stop("BTCUSD", 103)
    assert engine.positions["BTCUSD"].stop_loss == 103
    closed = engine.update_price("BTCUSD", 102)
    assert closed.close_reason == "STOP_LOSS"
    assert engine.snapshot().balance == 1_008
    assert not engine.positions


def test_storage_is_jsonl_and_csv_export_is_available(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
        stop_loss=95, take_profit=110,
    )
    engine.close_position("BTCUSD", 100, "MANUAL")
    records = engine.storage.load_latest()
    assert len(records) == 1
    assert json.loads(json.dumps(records[0]))["status"] == "CLOSED"
    assert engine.storage.export_csv(tmp_path / "export.csv").exists()


def test_candidate_entry_requires_execution_ready_contract(tmp_path):
    engine = make_engine(tmp_path)
    candidate = {
        "execution_ready": True,
        "symbol": "ETHUSD",
        "side": "BUY",
        "entry": 100,
        "stop_loss": 95,
        "take_profit": 110,
        "leverage": 2,
        "strategy": "VWAP Reversion",
    }
    position = engine.open_candidate(candidate, 1, session="morning")
    assert position.metadata["session"] == "morning"
    assert "morning" not in engine.session_report()

    with pytest.raises(ValueError, match="execution-ready"):
        engine.open_candidate({**candidate, "execution_ready": False}, 1)


def test_manual_and_system_sources_are_persisted_separately(tmp_path):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    engine = PaperTradingEngine(1_000, storage=storage)
    candidate = {
        "execution_ready": True, "symbol": "BTCUSD", "side": "BUY",
        "entry": 100, "stop_loss": 95, "take_profit": 110,
        "strategy": "VWAP Reversion",
    }

    engine.open_candidate({**candidate, "source": "PAPER_MANUAL"}, 1)
    engine.close_position("BTCUSD", 110, "TAKE_PROFIT")
    engine.open_candidate(
        {**candidate, "symbol": "ETHUSD", "source": "PAPER_SYSTEM"}, 1
    )

    opening_contexts = [
        item for item in storage.load_context() if "decision" in item
    ]
    assert [item["source"] for item in opening_contexts] == [
        "PAPER_MANUAL", "PAPER_SYSTEM"
    ]


def test_unknown_trade_source_is_rejected(tmp_path):
    engine = PaperTradingEngine(
        1_000, storage=PaperTradeStorage(tmp_path / "trades.jsonl")
    )
    candidate = {
        "execution_ready": True, "symbol": "BTCUSD", "side": "BUY",
        "entry": 100, "stop_loss": 95, "take_profit": 110,
        "strategy": "VWAP Reversion",
        "source": "LIVE_AUTOMATED",
    }

    with pytest.raises(ValueError, match="candidate source"):
        engine.open_candidate(candidate, 1)


def test_validation_status_does_not_claim_target_without_sample_size(tmp_path):
    engine = make_engine(tmp_path)
    assert engine.validation_status(target_win_rate=65, minimum_trades=30) == {
        "target_win_rate": 65,
        "minimum_trades": 30,
        "sample_size": 0,
        "win_rate": 0.0,
        "meets_target": False,
        "reliable": False,
    }


def test_open_position_and_lifecycle_recover_after_restart(tmp_path):
    storage_path = tmp_path / "trades.jsonl"
    engine = PaperTradingEngine(
        1_000, fee_rate=0.0, storage=PaperTradeStorage(storage_path)
    )
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=2, entry_price=100,
        stop_loss=95, take_profit=110,
    )
    engine.partial_exit("BTCUSD", 1, 105)
    engine.move_break_even("BTCUSD")

    recovered = PaperTradingEngine(
        1_000, fee_rate=0.0, storage=PaperTradeStorage(storage_path)
    )

    position = recovered.positions["BTCUSD"]
    assert position.remaining_quantity == 1
    assert position.stop_loss == 100
    assert len(recovered.storage.load_events()) == 3
    recovered.update_price("BTCUSD", 99)
    assert recovered.metrics()["trades"] == 1
    assert recovered.metrics()["net_pnl"] == 5


def test_repeated_state_snapshots_do_not_duplicate_performance_metrics(tmp_path):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    engine = PaperTradingEngine(1_000, storage=storage)
    engine.open_position(
        symbol="BTCUSD", side="BUY", quantity=1, entry_price=100,
        stop_loss=95, take_profit=110,
    )
    engine.trail_stop("BTCUSD", 99)
    engine.close_position("BTCUSD", 100, "MANUAL")

    assert len(storage.load()) == 3
    assert engine.metrics()["trades"] == 1


def test_decision_context_and_outcome_are_persisted(tmp_path):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    engine = PaperTradingEngine(1_000, fee_rate=0.0, storage=storage)
    candidate = {
        "execution_ready": True,
        "symbol": "BTCUSD",
        "side": "BUY",
        "entry": 100,
        "stop_loss": 95,
        "take_profit": 110,
        "strategy": "Trend Following",
        "timeframe": "1m",
        "indicators": {"rsi": 62},
        "candles": [{"close": 100}],
        "regime": {"state": "TRENDING"},
    }
    position = engine.open_candidate(candidate, 1)
    engine.close_position("BTCUSD", 110, "TAKE_PROFIT")

    context = storage.load_context()
    assert context[0]["trade_id"] == position.id
    assert context[0]["indicators"]["rsi"] == 62
    assert context[-1]["outcome"]["realized_pnl"] == 10


def test_strategy_research_requires_sample_and_positive_expectancy(tmp_path):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    engine = PaperTradingEngine(1_000, storage=storage)
    candidate = {
        "execution_ready": True, "symbol": "BTCUSD", "side": "BUY",
        "entry": 100, "stop_loss": 95, "take_profit": 110,
        "strategy": "Trend Following", "regime": {"state": "TRENDING"},
    }
    engine.open_candidate(candidate, 1)
    engine.close_position("BTCUSD", 110, "TAKE_PROFIT")

    report = engine.strategy_research(minimum_trades=2, target_win_rate=65)
    result = report["Trend Following|TRENDING"]
    assert result["reliable"] is False
    assert result["validated"] is False
