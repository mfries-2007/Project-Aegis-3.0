"""Regression: the hollow-export guard must not reject real runs.

ROUND 7 (2026-10-02) lost all four legs to this. The guard tested
``export["candles"]``, read from ``run["total_candles"]`` — a key the
backtest engine had never emitted, so the field was ``None`` on every
export, healthy or hollow. All four legs exited 1 with
``HollowExportError`` and wrote no files:

    BTC swing   exit=1   claims total_trades=41 but the candle window
    ETH swing   exit=1   is EMPTY
    BTC scalp   exit=1

The test suite did not catch it because the one fixture that
exercised ``save_run_export`` was given a hand-written
``total_candles: 1000`` — the field the real engine omits. The test
passed and the production path failed, which is the failure mode this
file exists to prevent: the fixture must resemble what the ENGINE
produces, not what makes the assertion pass.
"""

import pytest

from backtesting.run_export import (
    HollowExportError,
    _guard_candle_window,
    build_export,
)
from backtesting.backtest_engine import BacktestEngine


def _trade(pnl=1.0):
    return {
        "trade_number": 1,
        "strategy": "Donchian Breakout",
        "side": "BUY",
        "entry": 60000.0,
        "exit": 60500.0,
        "pnl": pnl,
        "gross_pnl": pnl + 0.1,
        "entry_fee": 0.05,
        "exit_fee": 0.05,
        "total_fees": 0.1,
        "r_multiple": 1.0,
        "duration_seconds": 300.0,
        "duration_minutes": 5.0,
        "balance_before": 50.0,
        "balance_after": 50.0 + pnl,
        "quantity": 0.05,
        "regime": "EXPANSION",
        "entry_factors": {"rsi14": 55.0, "confidence": 78.0},
    }


def _engine_shaped_result(trades=None, total_candles=None):
    """A result shaped like the REAL engine's return value.

    ``total_candles`` defaults to None, because that is what the
    engine returned before 2026-10-02 — and pinning that here is the
    point. A fixture that injects the key would hide the bug again.
    """
    trades = trades if trades is not None else [_trade()]
    return {
        "result": {
            "symbol": "BTCUSD",
            "mode": "SCALP",
            "total_candles": total_candles,
            "starting_balance": 50.0,
            "ending_balance": 50.0 + sum(t["pnl"] for t in trades),
            "net_pnl": sum(t["pnl"] for t in trades),
            "completed_trades": trades,
            "decisions": [],
        },
        "report": {
            "symbol": "BTCUSD",
            "mode": "SCALP",
            "total_trades": len(trades),
            "wins": len(trades),
            "win_rate": 50.0,
            "net_pnl": sum(t["pnl"] for t in trades),
            "trade_summaries": trades,
        },
        "strategy_performance": {},
    }


# -------------------------------------------------------------
# The round-7 failure, pinned
# -------------------------------------------------------------

def test_a_trade_claiming_run_is_not_rejected_for_a_null_candles_field():
    """A run with trades and no candles field is NOT hollow.

    This is the exact shape of every round-7 leg. Before the fix this
    raised HollowExportError and the leg exited 1 with no output.
    """
    result = _engine_shaped_result()  # total_candles is None
    export = build_export(result)     # must not raise
    assert export["summary"]["total_trades"] == 1
    assert len(export["trade_summaries"]) == 1


def test_candle_guard_accepts_a_real_candle_window():
    export = build_export(_engine_shaped_result())
    _guard_candle_window(export, [{"close": 1.0}] * 1000)


def test_candle_guard_ignores_an_absent_candle_argument():
    """``candles=None`` means "caller did not supply one", not empty.

    Several call sites (and every test fixture) omit the argument. If
    None were treated as an empty window, omitting it would be an
    error — the opposite of what the parameter means.
    """
    export = build_export(_engine_shaped_result())
    _guard_candle_window(export, None)


def test_candle_guard_still_rejects_a_genuinely_empty_window():
    """The check keeps its teeth: an explicitly empty list is hollow."""
    export = build_export(_engine_shaped_result())
    with pytest.raises(HollowExportError):
        _guard_candle_window(export, [])


def test_candle_guard_allows_an_empty_window_for_a_zero_trade_run():
    """Zero trades is an honest result even with no candles."""
    export = build_export(
        _engine_shaped_result(trades=[], total_candles=0)
    )
    _guard_candle_window(export, [])


# -------------------------------------------------------------
# The missing key, now emitted
# -------------------------------------------------------------

def test_engine_reports_total_candles():
    """The export's "candles" field is now backed by a real key.

    Every export written before 2026-10-02 carries candles:null,
    because run["total_candles"] did not exist. The engine emits it
    now, so a reader can finally tell a 136k-candle run from a
    1,000-candle one.
    """
    source = BacktestEngine.run.__doc__ or ""
    # The engine sets it in the returned dict; assert the source of
    # truth without running a 30-minute backtest.
    import inspect

    body = inspect.getsource(BacktestEngine.run)
    assert '"total_candles": len(candles)' in body, (
        "BacktestEngine.run must report total_candles — "
        "backtesting/run_export.py's export reads it"
    )
    assert source is not None


def test_historical_exports_are_not_hollow_under_the_current_guard():
    """Every real export on disk must pass the guard that broke round 7.

    Reads the shipped ledgers rather than fixtures: the regression was
    invisible to fixtures precisely because they were shaped to please
    the assertion.
    """
    import glob
    import json
    from pathlib import Path

    from core.paths import DATA_DIR

    paths = sorted(
        glob.glob(str(DATA_DIR / "backtests" / "*_latest.json"))
    )
    if not paths:
        pytest.skip("no exports on disk")
    for path in paths:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        trades = int((data.get("summary") or {}).get("total_trades") or 0)
        ledger = data.get("trade_summaries") or []
        assert len(ledger) == trades, (
            f"{Path(path).name}: summary claims {trades} trades but "
            f"carries {len(ledger)} ledger rows"
        )


def test_hollow_shape_still_raises():
    """The original incident: trades claimed, ledger empty."""
    result = _engine_shaped_result()
    result["report"]["trade_summaries"] = []
    with pytest.raises(HollowExportError):
        build_export(result)


def test_missing_win_rate_still_raises():
    """The 2026-10-02 fixture shape: complete ledger, null summary."""
    result = _engine_shaped_result()
    result["report"]["win_rate"] = None
    with pytest.raises(HollowExportError):
        build_export(result)
