import json

import pytest

import backtesting.dated_export as dated_export
from backtesting.dataset_manifest import build_dataset_manifest
from backtesting.experiment_registry import register_experiment
from backtesting.run_export import save_run_export


@pytest.fixture(autouse=True)
def _isolated_round_root(tmp_path, monkeypatch):
    """save_run_export archives into dated_export.round_dir() — keep
    the archive inside tmp so tests can never write into the REAL active
    round folder (2026-10-02 incident)."""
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


def test_dataset_manifest_is_deterministic_for_same_candles():
    candles = [{"time": 1, "open": 10, "high": 11, "low": 9, "close": 10}]
    first = build_dataset_manifest(candles, "BTCUSD", resolution="1m")
    second = build_dataset_manifest(candles, "BTCUSD", resolution="1m")
    assert first["manifest_hash"] == second["manifest_hash"]
    assert first["candle_hash"]


def test_registry_writes_immutable_experiment_record(tmp_path):
    experiment_id, path = register_experiment(
        manifest={"manifest_hash": "abc"},
        symbol="BTCUSD",
        mode="SCALP",
        parameters={"lookback": 20},
        registry_dir=tmp_path,
    )
    record = json.loads(path.read_text(encoding="utf-8"))
    assert path.name == f"{experiment_id}.json"
    assert record["status"] == "COMPLETED"
    assert record["parameters"]["lookback"] == 20


def test_export_contains_manifest_and_experiment_id(tmp_path):
    result = {
        "result": {"symbol": "BTCUSD", "mode": "SCALP"},
        "report": {"symbol": "BTCUSD", "mode": "SCALP", "net_pnl": 0},
        "strategy_performance": {},
    }
    path = save_run_export(
        result,
        destination=tmp_path / "run.json",
        candles=[{"time": 1, "close": 10}],
    )
    export = json.loads(path.read_text(encoding="utf-8"))
    assert export["experiment_id"]
    assert export["dataset_manifest"]["candle_count"] == 1
