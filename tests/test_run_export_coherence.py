"""A run export must not combine statistics from different runs."""

import json

import pytest

import backtesting.dated_export as dated_export
import backtesting.run_export as run_export


@pytest.fixture(autouse=True)
def isolate_exports(tmp_path, monkeypatch):
    output = tmp_path / "output"
    output.mkdir()
    monkeypatch.setattr(dated_export, "OUTPUT_ROOT", output)
    monkeypatch.setattr(dated_export, "ROUND_STATE", output / ".state.json")
    monkeypatch.setattr(dated_export, "RUNNER_LOCK", tmp_path / "round.lock")
    return tmp_path


def _result():
    trades = [
        {"trade_number": 1, "pnl": 8.0},
        {"trade_number": 2, "pnl": -3.0},
    ]
    return {
        "result": {"symbol": "BTCUSD", "mode": "SCALP", "total_candles": 500},
        "report": {
            "symbol": "BTCUSD",
            "mode": "SCALP",
            "starting_balance": 100.0,
            "ending_balance": 105.0,
            "net_pnl": 5.0,
            "total_trades": 2,
            "total_decisions": 500,
            "skipped": 0,
            "wins": 1,
            "losses": 1,
            "win_rate": 50.0,
            "expectancy": 2.5,
            "trade_summaries": trades,
        },
        "strategy_performance": {},
    }


def test_export_refuses_summary_trade_count_mismatch(tmp_path):
    result = _result()
    result["report"]["total_trades"] = 3
    destination = tmp_path / "run.json"

    with pytest.raises(run_export.HollowExportError, match="summary.total_trades"):
        run_export.save_run_export(result, destination=destination)

    assert not destination.exists()
    assert not (tmp_path / "experiments").exists()


def test_export_refuses_bootstrap_trade_count_mismatch(tmp_path, monkeypatch):
    result = _result()
    monkeypatch.setattr(
        run_export,
        "bootstrap_expectancy",
        lambda trades: {
            "trades": len(trades) + 1,
            "expectancy": 2.5,
            "prob_expectancy_leq_zero": 0.0,
        },
    )
    destination = tmp_path / "run.json"

    with pytest.raises(run_export.HollowExportError, match="expectancy_ci.trades"):
        run_export.save_run_export(result, destination=destination)

    assert not destination.exists()
    assert not (tmp_path / "experiments").exists()


def test_export_refuses_expectancy_mismatch(tmp_path, monkeypatch):
    result = _result()
    result["report"]["expectancy"] = -2.5
    destination = tmp_path / "run.json"

    with pytest.raises(run_export.HollowExportError, match="summary.expectancy"):
        run_export.save_run_export(result, destination=destination)

    assert not destination.exists()
    assert not (tmp_path / "experiments").exists()


def test_coherent_export_registers_summary_matching_bootstrap(tmp_path):
    destination = tmp_path / "run.json"

    output = run_export.save_run_export(
        _result(), destination=destination,
        candles=[{"time": 1, "open": 1, "high": 1, "low": 1, "close": 1}],
    )
    export = json.loads(output.read_text(encoding="utf-8"))
    registry = json.loads(
        (tmp_path / "experiments" / f"{export['experiment_id']}.json").read_text(
            encoding="utf-8"
        )
    )

    assert export["expectancy_ci"]["trades"] == export["summary"]["total_trades"]
    assert export["expectancy_ci"]["expectancy"] == pytest.approx(
        export["summary"]["expectancy"]
    )
    assert registry["result_summary"]["total_trades"] == 2
