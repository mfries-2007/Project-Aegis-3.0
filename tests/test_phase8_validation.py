"""Phase 8 paper-trading validation report."""

from paper_trading.engine import PaperTradingEngine
from paper_trading.models import TradeDirection
from paper_trading.storage import PaperTradeStorage
from paper_trading.validation import (
    build_validation_report,
    print_report,
    save_validation_report,
)


def make_engine(tmp_path, fee_rate=0.0):
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    return PaperTradingEngine(1_000, fee_rate=fee_rate, storage=storage)


def run_trade(engine, candidate, quantity, close_price, reason):
    position = engine.open_candidate(candidate, quantity)
    closed = engine.close_position(position.symbol, close_price, reason)
    return closed


def candidate(symbol, source, side="BUY", strategy="Trend Following"):
    if side == "SELL":
        stop_loss, take_profit = 105, 90
    else:
        stop_loss, take_profit = 95, 110
    return {
        "execution_ready": True,
        "symbol": symbol,
        "side": side,
        "entry": 100,
        "stop_loss": stop_loss,
        "take_profit": take_profit,
        "strategy": strategy,
        "timeframe": "1m",
        "source": source,
        "regime": {"state": "TRENDING_BULL"},
    }


def test_sources_are_reported_separately(tmp_path):
    engine = make_engine(tmp_path)
    run_trade(engine, candidate("BTCUSD", "PAPER_MANUAL"), 1, 110, "TAKE_PROFIT")
    run_trade(
        engine,
        candidate("ETHUSD", "PAPER_SYSTEM", side="SELL"),
        1,
        90,
        "TAKE_PROFIT",
    )

    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    report = build_validation_report(storage.load_latest(), storage.load_context())

    assert report["sources"]["manual"]["trades"] == 1
    assert report["sources"]["system"]["trades"] == 1
    assert report["sources"]["unspecified"]["trades"] == 0
    assert report["checklist"]["sources_separated"]["passed"] is True


def test_trades_without_any_source_land_in_unspecified_and_fail_gate(tmp_path):
    # A trade with no context AND no metadata source cannot be attributed.
    orphan = {
        "id": "orphan-1",
        "symbol": "BTCUSD",
        "status": "CLOSED",
        "realized_pnl": 5.0,
        "closed_at": "2026-09-17T10:20:00Z",
        "metadata": {},
    }

    report = build_validation_report([orphan], [])

    assert report["sources"]["unspecified"]["trades"] == 1
    assert report["checklist"]["sources_separated"]["passed"] is False
    assert report["exit_criteria_met"] is False


def test_metadata_source_is_fallback_when_context_missing(tmp_path):
    engine = make_engine(tmp_path)
    run_trade(engine, candidate("BTCUSD", "PAPER_MANUAL"), 1, 110, "TAKE_PROFIT")

    # Contexts dropped: trade metadata still identifies the source.
    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    report = build_validation_report(storage.load_latest(), [])

    assert report["sources"]["manual"]["trades"] == 1
    assert report["sources"]["unspecified"]["trades"] == 0
    assert report["checklist"]["sources_separated"]["passed"] is True


def test_consecutive_loss_gate(tmp_path):
    engine = make_engine(tmp_path)
    # Six consecutive losses breach the default gate of five.
    for index in range(6):
        run_trade(
            engine,
            candidate(f"BTCUSD{index}", "PAPER_MANUAL"),
            1,
            95,
            "STOP_LOSS",
        )

    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    report = build_validation_report(storage.load_latest(), storage.load_context())

    assert report["risk_gates"]["worst_consecutive_loss_streak"] == 6
    assert report["risk_gates"]["consecutive_loss_gate_passed"] is False
    assert report["checklist"]["risk_gates"]["passed"] is False


def test_both_symbols_gate_requires_btc_and_eth():
    orphan_btc = {
        "id": "orphan-1",
        "symbol": "BTCUSD",
        "status": "CLOSED",
        "realized_pnl": 5.0,
        "closed_at": "2026-09-17T10:20:00Z",
        "metadata": {"source": "PAPER_MANUAL"},
    }

    report = build_validation_report([orphan_btc], [])

    assert report["checklist"]["both_symbols_represented"]["passed"] is False
    assert report["exit_criteria_met"] is False


def test_minimum_sample_and_target_checklist(tmp_path):
    engine = make_engine(tmp_path)
    for index in range(4):
        run_trade(
            engine, candidate(f"BTCUSD{index}", "PAPER_MANUAL"), 1, 110, "TAKE_PROFIT"
        )

    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    report = build_validation_report(
        storage.load_latest(),
        storage.load_context(),
        minimum_sample=30,
        target_win_rate=75.0,
    )

    assert report["overall"]["trades"] == 4
    assert report["overall"]["win_rate"] == 100.0
    # Win rate meets the target but the sample is too small.
    assert report["checklist"]["minimum_sample"]["passed"] is False
    assert report["checklist"]["target_win_rate"]["passed"] is False
    assert report["exit_criteria_met"] is False


def test_report_persists_and_prints(tmp_path):
    engine = make_engine(tmp_path)
    run_trade(engine, candidate("BTCUSD", "PAPER_MANUAL"), 1, 110, "TAKE_PROFIT")

    storage = PaperTradeStorage(tmp_path / "trades.jsonl")
    report = build_validation_report(storage.load_latest(), storage.load_context())

    path = save_validation_report(report, destination=tmp_path / "report.json")
    assert path.exists()

    printed = []
    print_report(report, _print=printed.append)
    assert any("Phase 8" in line for line in printed)


def test_service_facade_exposes_validation_report(tmp_path):
    from app.services.paper_trading_service import PaperTradingService

    service = PaperTradingService(
        initial_balance=1_000,
        storage_path=tmp_path / "trades.jsonl",
    )
    service.set_enabled(True)
    service.open_candidate(candidate("BTCUSD", "PAPER_MANUAL"), 1)
    service.close_position("BTCUSD", 110, "TAKE_PROFIT")

    report = service.validation_report()

    assert report["phase"] == 8
    assert report["overall"]["trades"] == 1
