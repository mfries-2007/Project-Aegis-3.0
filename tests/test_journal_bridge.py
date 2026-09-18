"""Tests for the paper-trading -> journal bridge (readiness Step 2)."""

import pytest

from journal.journal_engine import JournalEngine
from paper_trading.engine import PaperTradingEngine
from paper_trading.journal_bridge import (
    build_journal_record,
    record_closed_position,
)
from paper_trading.models import TradeDirection
from paper_trading.storage import PaperTradeStorage


def make_engine(tmp_path) -> PaperTradingEngine:
    return PaperTradingEngine(
        initial_balance=10_000,
        fee_rate=0.0,
        storage=PaperTradeStorage(tmp_path / "trades.jsonl"),
    )


def open_and_close(engine, trade_id, strategy="Pullback", metadata=None):
    engine.open_position(
        symbol="BTCUSD",
        side=TradeDirection.BUY,
        quantity=0.001,
        entry_price=77_900.0,
        stop_loss=77_800.0,
        take_profit=78_100.0,
        strategy=strategy,
        signal_id="SIG-1",
        timeframe="1m",
        id=trade_id,
        metadata=metadata or {"session": "LONDON"},
    )    # Open-time decision context, exactly as open_candidate persists it.
    engine.storage.save_context(
        {
            "trade_id": trade_id,
            "decision": {
                "strategy": "Breakout",
                "confidence": 72,
                "reasons": ["squeeze release", "trend vote"],
                "risk_score": 0.35,
            },
            "indicators": {"rsi": 31.5, "atr": 120.0},
            "orderbook": {"bids": 3, "asks": 2},
            "regime": "TRENDING_BULL",
            "market_snapshot": {"close": 77_900.0},
        }
    )
    return engine.close_position("BTCUSD", price=78_100.0, reason="TP")


def test_bridge_writes_hash_chained_record(tmp_path):
    engine = make_engine(tmp_path)
    position = open_and_close(engine, "abc")  # record_id becomes paper-abc
    journal = JournalEngine(tmp_path / "journal.jsonl")

    result = record_closed_position(position, storage=engine.storage, journal=journal)

    assert result["record_id"] == "paper-abc"
    assert result["symbol"] == "BTCUSD"
    assert result["outcome"] == "WIN"
    assert result["market_regime"] == "TRENDING_BULL"
    assert result["confidence"] == 72
    assert result["strategy"] == "Pullback"  # position strategy wins
    assert result["session"] == "LONDON"
    assert result["indicators"]["rsi"] == 31.5
    assert result["orderbook_summary"] == {"bids": 3, "asks": 2}
    assert result["realized_pnl"] > 0
    assert result["exit_reason"] == "TP"
    # hash chain fields
    assert result["prev_hash"] == ""
    assert len(result["integrity_hash"]) == 64
    assert (tmp_path / "journal.jsonl").exists()


def test_second_record_chains_to_first(tmp_path):
    engine = make_engine(tmp_path)
    journal = JournalEngine(tmp_path / "journal.jsonl")

    first = record_closed_position(
        open_and_close(engine, "t1"), storage=engine.storage, journal=journal
    )
    second = record_closed_position(
        open_and_close(engine, "t2"), storage=engine.storage, journal=journal
    )
    assert second["prev_hash"] == first["integrity_hash"]


def test_missing_context_still_journals(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="BTCUSD",
        side=TradeDirection.BUY,
        quantity=0.001,
        entry_price=77_900.0,
        stop_loss=77_800.0,
        take_profit=78_100.0,
        strategy="Pullback",
        id="no-ctx",
    )
    position = engine.close_position("BTCUSD", price=78_000.0, reason="MANUAL")
    journal = JournalEngine(tmp_path / "journal.jsonl")

    result = record_closed_position(position, storage=engine.storage, journal=journal)

    assert result["record_id"] == "paper-no-ctx"
    assert result["indicators"] == {}
    assert result["confidence"] == 0.0


def test_journal_duplicate_detection_fires(tmp_path):
    engine = make_engine(tmp_path)
    position = open_and_close(engine, "dup-1")
    journal = JournalEngine(tmp_path / "journal.jsonl")
    record_closed_position(position, storage=engine.storage, journal=journal)
    record_closed_position(position, storage=engine.storage, journal=journal)
    assert journal.get_duplicates() == ["paper-dup-1"]


def test_engine_close_hook_uses_default_journal(tmp_path, monkeypatch):
    """The engine hook fires on close and writes through DEFAULT_JOURNAL."""
    from paper_trading import journal_bridge

    redirected = JournalEngine(tmp_path / "journal.jsonl")
    monkeypatch.setattr(journal_bridge, "DEFAULT_JOURNAL", redirected)

    engine = make_engine(tmp_path)
    open_and_close(engine, "hook-1")

    lines = (tmp_path / "journal.jsonl").read_text().splitlines()
    assert len(lines) == 1


def test_hook_failure_never_breaks_trading(tmp_path, monkeypatch, capsys):
    from paper_trading import journal_bridge

    class BrokenJournal:
        def append(self, record):
            raise RuntimeError("disk on fire")

    monkeypatch.setattr(journal_bridge, "DEFAULT_JOURNAL", BrokenJournal())
    engine = make_engine(tmp_path)
    position = open_and_close(engine, "broken-1")

    assert position.status.value == "CLOSED"
    assert "JOURNAL BRIDGE" in capsys.readouterr().out


def test_build_journal_record_planned_rr(tmp_path):
    engine = make_engine(tmp_path)
    engine.open_position(
        symbol="ETHUSD",
        side=TradeDirection.SELL,
        quantity=0.01,
        entry_price=3_000.0,
        stop_loss=3_010.0,
        take_profit=2_970.0,
        strategy="Range",
        id="rr-1",
    )
    position = engine.close_position("ETHUSD", price=2_970.0, reason="TP")
    record = build_journal_record(position, {})
    assert record.trade_quality["rr_planned"] == pytest.approx(3.0)
    assert record.recommendation == "SELL"
