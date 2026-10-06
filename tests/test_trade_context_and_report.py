"""Tests: trade-context carry-through, backtest factors, compact report/export."""

import io
from contextlib import redirect_stdout

import pytest

import backtesting.dated_export as dated_export
from backtesting.backtest_engine import (
    BacktestEngine,
    _entry_factors,
    _regime_label,
)
from backtesting.launcher_report import MAX_LEDGER_ROWS, print_strategy_report
from backtesting.run_export import build_export, save_run_export
from core.quiet import backtest_quiet, quiet_backtest
from reports.excel_export import TRADE_COLUMNS


@pytest.fixture(autouse=True)
def _isolated_round_root(tmp_path, monkeypatch):
    """save_run_export archives into dated_export.round_dir() — without
    this, unpatched tests write fixture junk into the REAL active round
    folder (2026-10-02: run.json + a hollow BTCUSD_SCALP_latest.json
    landed in the live round folder at 12:22)."""
    out = tmp_path / "output"
    out.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(dated_export, "OUTPUT_ROOT", out)
    monkeypatch.setattr(
        dated_export, "ROUND_STATE", out / ".round_state.json"
    )
    monkeypatch.setattr(
        dated_export, "RUNNER_LOCK", tmp_path / "round.lock"
    )
    return out


# ---------------------------------------------------------------
# Trade path: strategy / regime / mode land in trade rows
# ---------------------------------------------------------------


def test_trade_database_save_carries_regime_and_mode(tmp_path):
    import sqlite3

    from storage.database.trade_database import TradeDatabase

    db = TradeDatabase()
    db.connection = sqlite3.connect(tmp_path / "t.db")
    db.create_table()
    db.migrate()
    db.save(
        {
            "symbol": "BTCUSD",
            "strategy": "Pullback",
            "side": "BUY",
            "entry": 60000.0,
            "exit": 61000.0,
            "pnl": 9.9,
            "regime": "TRENDING_BULL",
            "mode": "SCALP",
        }
    )
    rows = db.all()
    assert rows[0]["regime"] == "TRENDING_BULL"
    assert rows[0]["trade_mode"] == "SCALP"


def test_trade_logger_record_includes_regime():
    from storage.trade_logger import TradeLogger

    logger = TradeLogger()
    record = None
    try:
        record = logger.save(
            {
                "signal_id": "TEST-REGIME-1",
                "state": "CLOSED",
                "exit": 61000.0,
                "pnl": 9.9,
                "symbol": "BTCUSD",
                "side": "BUY",
                "regime": "TRENDING_BULL",
                "mode": "SCALP",
            }
        )
        assert record is not None
        assert record["regime"] == "TRENDING_BULL"
        assert record["mode"] == "SCALP"
    finally:
        if record:
            from storage.data_manager import DataManager

            path = DataManager().trade_file
            lines = [
                line
                for line in path.read_text(encoding="utf-8").splitlines()
                if "TEST-REGIME-1" not in line
            ]
            path.write_text("\n".join(lines) + "\n", encoding="utf-8")
            logger._saved_signal_ids.discard("TEST-REGIME-1")


def test_normalize_signal_trade_maps_regime_and_mode():
    from reports.excel_export import normalize_signal_trade

    row = normalize_signal_trade(
        {
            "id": 7,
            "strategy": "Pullback",
            "regime": "TRENDING_BULL",
            "trade_mode": "SWING",
            "pnl": 5.0,
        }
    )
    assert row["regime"] == "TRENDING_BULL"
    assert row["mode"] == "SWING"


def test_build_record_uses_carry_through_fields():
    from learning.database import LearningDatabase

    record = LearningDatabase().build_record(
        {
            "id": 9,
            "strategy": "Breakout",
            "regime": "EXPANSION",
            "mode": "SCALP",
            "pnl": 3.0,
        }
    )
    assert record["regime"] == "EXPANSION"
    assert record["session"] == "SCALP"
    assert record["strategy"] == "Breakout"


def test_build_record_carries_the_real_hold_span():
    """The corpus's hold span is the pair (opened_at, closed_at) — and
    `timestamp` used to be stamped at INSERT time, i.e. the OPEN
    instant, so mapping it into closed_at collapsed every hold to a
    point and left purge-overlaps UNDECIDABLE. The real edges must win
    when present; timestamp stays only as the legacy fallback."""
    from learning.database import LearningDatabase

    record = LearningDatabase().build_record(
        {
            "id": 11,
            "opened_at": "2026-10-05T10:00:00+05:30",
            "closed_at": "2026-10-05T11:30:00+05:30",
            "timestamp": "2026-10-05T09:59:59+05:30",
        }
    )
    assert record["opened_at"] == "2026-10-05T10:00:00+05:30"
    assert record["closed_at"] == "2026-10-05T11:30:00+05:30"

    legacy = LearningDatabase().build_record(
        {"id": 12, "timestamp": "2026-09-01T10:00:00+05:30"}
    )
    assert legacy["opened_at"] is None
    assert legacy["closed_at"] == "2026-09-01T10:00:00+05:30"


# ---------------------------------------------------------------
# Backtest engine: regime + entry factors
# ---------------------------------------------------------------


def test_regime_label_from_market_state():
    assert _regime_label({"state": "expansion"}) == "EXPANSION"
    assert _regime_label("CONSOLIDATION") == "CONSOLIDATION"
    assert _regime_label(None) is None
    assert _regime_label({}) is None


def test_entry_factors_extract_indicator_row():
    factors = _entry_factors(
        {
            "rsi14": 61.2,
            "atr14": 140.5,
            "ema20": 59800.0,
            "ema50": 59400.0,
            "macd": {"macd": 12.3},
        },
        {
            "confidence": 78,
            "risk_score": 22,
            "entry": 60000.0,
            "stop_loss": 59500.0,
            "take_profit": 61200.0,
        },
    )
    assert factors["rsi14"] == 61.2
    assert factors["macd"] == 12.3
    assert factors["confidence"] == 78.0
    assert factors["take_profit"] == 61200.0


def test_entry_factors_tolerate_missing_indicators():
    factors = _entry_factors(None, {})
    assert factors["rsi14"] is None
    assert factors["macd"] is None


def test_engine_default_fee_rate_is_gst_inclusive():
    assert BacktestEngine.DEFAULT_FEE_RATE > 0.0005


# ---------------------------------------------------------------
# Report: long/short splits + factor-rich ledger
# ---------------------------------------------------------------


def _trade(number, side, pnl, strategy="Pullback"):
    return {
        "trade_number": number,
        "strategy": strategy,
        "side": side,
        "entry": 60000.0,
        "exit": 60500.0,
        "pnl": pnl,
        "gross_pnl": pnl + 0.1,
        "total_fees": 0.1,
        "r_multiple": 1.0,
        "duration_seconds": 300.0,
        "duration_minutes": 5.0,
        "balance_after": 2.0 + pnl,
        "regime": "EXPANSION",
        "entry_factors": {"rsi14": 55.0, "confidence": 70.0},
    }


def _run_result(trades):
    return {
        "result": {
            "symbol": "BTCUSD",
            "mode": "SCALP",
            # Non-empty candle window: the hollow-export guard refuses
            # trade-claiming exports without one (2026-10-02).
            "total_candles": 1000,
            "starting_balance": 2.0,
            "ending_balance": 2.0 + sum(t["pnl"] for t in trades),
            "net_pnl": sum(t["pnl"] for t in trades),
            "completed_trades": trades,
            "decisions": [],
        },
        "report": {},
        "strategy_performance": {},
    }


def test_report_strategy_stats_include_side_splits():
    from backtesting.backtest_report import BacktestReport

    report = BacktestReport().generate(
        _run_result(
            [
                _trade(1, "BUY", 10.0),
                _trade(2, "SELL", -4.0),
                _trade(3, "SELL", 6.0, strategy="Breakout"),
            ]
        )["result"]
    )
    pullback = report["strategy_stats"]["Pullback"]
    assert pullback["long_trades"] == 1
    assert pullback["long_pnl"] == 10.0
    assert pullback["short_trades"] == 1
    assert pullback["short_pnl"] == -4.0
    assert pullback["long_win_rate"] == 100.0
    assert pullback["short_win_rate"] == 0.0
    breakout = report["strategy_stats"]["Breakout"]
    assert breakout["short_trades"] == 1
    assert breakout["short_pnl"] == 6.0
    summary = report["trade_summaries"][0]
    assert summary["regime"] == "EXPANSION"
    assert summary["entry_factors"]["rsi14"] == 55.0


def test_print_strategy_report_caps_ledger_and_shows_factors():
    from backtesting.backtest_report import BacktestReport

    trades = [_trade(i, "BUY", 1.0) for i in range(1, MAX_LEDGER_ROWS + 6)]
    result = _run_result(trades)
    result["report"] = BacktestReport().generate(result["result"])
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        print_strategy_report(result)
    text = buffer.getvalue()
    assert "Long (n / PnL / WR)" in text
    assert str(MAX_LEDGER_ROWS) in text
    assert "RSI" in text
    assert "55.0" in text
    assert "omitted" in text


# ---------------------------------------------------------------
# Compact export
# ---------------------------------------------------------------


def test_build_export_is_compact_and_factor_rich():
    from backtesting.backtest_report import BacktestReport

    trades = [_trade(i, "BUY", 1.0) for i in range(1, 60)]
    result = _run_result(trades)
    result["report"] = BacktestReport().generate(result["result"])
    export = build_export(result)
    assert export["summary"]["long_pnl"] == 59.0
    assert len(export["trade_summaries"]) == 59
    assert export["trade_summaries"][0]["entry_factors"]["rsi14"] == 55.0
    assert "decisions" not in export


def test_save_run_export_writes_json(tmp_path):
    result = _run_result([_trade(1, "BUY", 1.0)])
    result["report"] = {
        "symbol": "BTCUSD",
        "mode": "SCALP",
        "net_pnl": 1.0,
        "total_trades": 1,
        "win_rate": 100.0,
        # Hollow guard: the ledger must match the claimed total_trades.
        "trade_summaries": [{"pnl": 1.0}],
    }
    path = save_run_export(result, destination=tmp_path / "run.json")
    assert path.exists()
    assert "net_pnl" in path.read_text(encoding="utf-8")


def test_save_run_export_default_destination(tmp_path, monkeypatch):
    """Regression 2026-09-22: the four launchers pass no destination; the
    registry integration dropped the ``_default_path`` fallback, so every
    overnight round burned its full compute then died on
    ``destination.parent`` with destination None. destination=None must
    resolve to data/backtests/{SYMBOL}_{MODE}_latest.json."""
    import backtesting.run_export as run_export_module

    monkeypatch.setattr(run_export_module, "DATA_DIR", tmp_path)
    result = _run_result([_trade(1, "BUY", 1.0)])
    result["report"] = {
        "symbol": "BTCUSD",
        "mode": "SCALP",
        "net_pnl": 1.0,
        "total_trades": 1,
        "win_rate": 100.0,
        # Hollow guard: the ledger must match the claimed total_trades.
        "trade_summaries": [{"pnl": 1.0}],
    }
    path = save_run_export(result)
    assert path == tmp_path / "backtests" / "BTCUSD_SCALP_latest.json"
    assert path.exists()


def test_excel_columns_include_regime_and_mode():
    assert "regime" in TRADE_COLUMNS
    assert "mode" in TRADE_COLUMNS


# ---------------------------------------------------------------
# Quiet mode
# ---------------------------------------------------------------


def test_quiet_backtest_suppresses_stdout():
    import sys

    original = sys.stdout
    with quiet_backtest(enabled=True):
        print("noise that must vanish")
        assert sys.stdout is not original
    assert sys.stdout is original


def test_quiet_backtest_sink_keeps_nothing():
    """Regression: the suppressed stdout used to be a growing StringIO
    (hundreds of MB over a 93k-candle run, which is what pushed the
    2026-09-24 round's working set to 1.77 GB). It must discard writes."""
    import sys
    import tracemalloc

    tracemalloc.start()
    try:
        with quiet_backtest(enabled=True):
            for _ in range(20000):
                print("per-candle diagnostic line " + "x" * 120)
            sink = sys.stdout
            before, _ = tracemalloc.get_traced_memory()
        after, _ = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()

    assert not hasattr(sink, "getvalue")  # nothing buffered to read back
    assert after - before < 1_000_000  # ~2.6 MB of writes retained nothing


def test_backtest_quiet_env_override(monkeypatch):
    monkeypatch.setenv("AEGIS_BACKTEST_QUIET", "0")
    assert backtest_quiet() is False
    monkeypatch.setenv("AEGIS_BACKTEST_QUIET", "1")
    assert backtest_quiet() is True
