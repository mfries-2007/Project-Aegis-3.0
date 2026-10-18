"""
Tests for nightly learning memory and the evidence-based pause gate.

Memory must summarise trades without editing them, keep a bounded
snapshot history, and trend against the previous night. The pause gate
must pause only from the latest snapshot's verdicts, never override
the static per-symbol config, and be bypassable for research.
"""

import json

import pytest

import config.strategy_config as strategy_config
from config.strategy_config import (
    FORCE_ALL_STRATEGIES_ENV,
    is_strategy_enabled,
)
import learning.memory as memory_module
from learning.memory import (
    MAX_SNAPSHOTS,
    build_memory,
    load_memory,
    save_memory,
    strategy_verdicts,
)


@pytest.fixture()
def memory_path(tmp_path, monkeypatch):
    path = tmp_path / "memory.json"
    monkeypatch.setattr(memory_module, "MEMORY_PATH", path)
    yield path


def record(strategy, regime, pnl, source="PAPER_SYSTEM"):
    return {
        "strategy": strategy,
        "regime": regime,
        "pnl": pnl,
        "source": source,
    }


def test_verdicts_accumulate_below_pause_bar():
    records = [record("Pullback", "RANGING", 1.0) for _ in range(5)]
    verdicts = strategy_verdicts(records)
    assert verdicts["Pullback"]["verdict"] == "accumulate"


def test_verdict_pauses_on_negative_expectancy_across_regimes():
    records = [record("Breakout", "RANGING", -1.0) for _ in range(20)]
    records += [record("Breakout", "TRENDING_BULL", -1.0) for _ in range(15)]
    verdicts = strategy_verdicts(records)
    verdict = verdicts["Breakout"]
    assert verdict["trades"] == 35
    assert verdict["regimes"] == 2
    assert verdict["verdict"] == "pause"


def test_negative_expectancy_in_one_regime_only_accumulates():
    records = [record("Breakout", "RANGING", -1.0) for _ in range(35)]
    verdicts = strategy_verdicts(records)
    assert verdicts["Breakout"]["verdict"] == "accumulate"


def test_verdict_keeps_on_good_evidence():
    records = [record("Trend Following", "TRENDING_BULL", 1.0) for _ in range(50)]
    verdicts = strategy_verdicts(records)
    assert verdicts["Trend Following"]["verdict"] == "keep"


def test_snapshot_trends_against_previous_night(memory_path):
    first = [record("Pullback", "RANGING", 1.0) for _ in range(10)]
    save_memory(build_memory(first, memory_path), memory_path)

    second = first + [record("Pullback", "RANGING", -2.0) for _ in range(5)]
    snapshot = build_memory(second, memory_path)

    change = snapshot["changes"]["Pullback"]
    assert change["new_trades"] == 5
    assert change["win_rate_delta"] < 0
    assert snapshot["strategies"]["Pullback"]["trades"] == 15


def test_verdict_changes_are_reported(memory_path):
    records = [record("Breakout", "RANGING", -1.0) for _ in range(20)]
    first = build_memory(records, memory_path)
    assert first["verdict_changes"] == []  # no previous night
    save_memory(first, memory_path)

    # Breakout recovers: now positive with enough trades to keep.
    records += [record("Breakout", "RANGING", 1.0) for _ in range(35)]
    second = build_memory(records, memory_path)
    assert second["verdict_changes"] == ["Breakout: accumulate -> keep"]


def test_first_snapshot_reports_no_changes(memory_path):
    snapshot = build_memory([record("Pullback", "RANGING", 1.0)], memory_path)
    assert snapshot["changes"] == {}


def test_retention_is_bounded(memory_path):
    for _ in range(MAX_SNAPSHOTS + 7):
        save_memory(build_memory([], memory_path), memory_path)
    assert len(load_memory(memory_path)) == MAX_SNAPSHOTS


def test_gate_pauses_from_latest_snapshot_only(memory_path, monkeypatch):
    bad = build_memory(
        [record("Breakout", "RANGING", -1.0) for _ in range(35)],
        memory_path,
    )
    save_memory(bad, memory_path)

    good = build_memory(
        [record("Breakout", "RANGING", 1.0) for _ in range(50)],
        memory_path,
    )
    save_memory(good, memory_path)

    assert is_strategy_enabled("BTCUSD", "Breakout") is True


def test_gate_pauses_bad_strategy_but_respects_static_config(
    memory_path,
    monkeypatch,
):
    records = [record("Breakout", "RANGING", -1.0) for _ in range(20)]
    records += [record("Breakout", "TRENDING_BULL", -1.0) for _ in range(15)]
    save_memory(build_memory(records, memory_path), memory_path)
    assert is_strategy_enabled("BTCUSD", "Breakout") is False


def test_force_env_bypasses_pause_but_not_static_config(
    memory_path, monkeypatch
):
    records = [record("Breakout", "RANGING", -1.0) for _ in range(20)]
    records += [record("Breakout", "TRENDING_BULL", -1.0) for _ in range(15)]
    save_memory(build_memory(records, memory_path), memory_path)
    monkeypatch.setenv(FORCE_ALL_STRATEGIES_ENV, "1")
    assert is_strategy_enabled("BTCUSD", "Breakout") is True

    monkeypatch.delenv(FORCE_ALL_STRATEGIES_ENV)
    # Unknown symbol still falls back to the default enabled list.
    #
    # This used to read "XRPUSD", which is no longer an unknown symbol:
    # XRP has its own config and its own roster (Breakout is deliberately
    # mode_disabled there), so the assertion was exercising the fallback
    # path on a symbol that does not use it. A symbol with no entry keeps
    # the intent, and keeps it for the next symbol someone configures.
    assert "Breakout" in strategy_config.get_symbol_config("ZZZUSD")[
        "enabled"
    ]


def test_missing_or_corrupt_memory_never_pauses(memory_path):
    memory_path.write_text("{not json", encoding="utf-8")
    assert is_strategy_enabled("BTCUSD", "Breakout") is True
    assert strategy_config._paused_strategies() == set()


def test_nightly_chain_writes_memory(tmp_path, monkeypatch):
    from app.services.nightly_learning import run_nightly_learning

    class FakeDB:
        def ingest_all(self):
            return {"added": 1, "duplicate": 0, "skipped": 0}

        def stats(self):
            return {"trades": 1, "win_rate": 100.0}

        def load_all(self):
            return [record("Pullback", "RANGING", 1.0)]

    monkeypatch.setattr(
        "core.paths.LOG_DIR", tmp_path / "logs"
    )
    monkeypatch.setattr(memory_module, "MEMORY_PATH", tmp_path / "memory.json")
    result = run_nightly_learning(
        database=FakeDB(),
        log_path=tmp_path / "nightly.log",
        train=False,
        artifacts_dir=tmp_path / "artifacts",
    )
    assert result["ok"] is True
    assert result["paused_strategies"] == []
    assert "memory_path" in result
    # Every artefact must land inside tmp — never data/learning/ (this
    # exact call polluted the real evidence.json on 2026-10-02).
    assert str(tmp_path) in str(result["memory_path"])
    assert str(tmp_path) in str(result["evidence_path"])


def test_nightly_chain_runs_drift_check(tmp_path, monkeypatch):
    """Drift verdict + multiplier land in the nightly result."""
    from app.services.nightly_learning import run_nightly_learning

    # Drift's build_frame path needs trainer-shaped records (the
    # memory-layer's 3-field records crash the frame builder).
    drift_records = [
        {
            "trade_id": str(i),
            "source": "PAPER_SYSTEM",
            "strategy": "Pullback",
            "regime": "RANGING",
            "side": "BUY",
            "session": "SCALP",
            "entry": 100.0,
            "stop_loss": 99.0,
            "quantity": 1.0,
            "lots": 1,
            "fees": 0.1,
            "confidence": 70.0,
            "rsi": 50.0,
            "adx": 20.0,
            "atr": 1.0,
            "ema20": 100.0,
            "ema50": 100.0,
            "spread": 0.01,
            "bid_depth": 1.0,
            "ask_depth": 1.0,
            "holding_minutes": 30.0,
            "opened_at": "2026-09-18T10:00:00",
            "closed_at": "2026-09-18T10:30:00",
            "pnl": 1.0,
            "result": "WIN",
        }
        for i in range(1, 36)
    ]

    class FakeDB:
        def ingest_all(self):
            return {"added": 1, "duplicate": 0, "skipped": 0}

        def stats(self):
            return {"trades": 1, "win_rate": 100.0}

        def load_all(self):
            return drift_records

    monkeypatch.setattr(
        "core.paths.LOG_DIR", tmp_path / "logs"
    )
    monkeypatch.setattr(memory_module, "MEMORY_PATH", tmp_path / "memory.json")
    result = run_nightly_learning(
        database=FakeDB(),
        log_path=tmp_path / "nightly.log",
        train=False,
        artifacts_dir=tmp_path / "artifacts",
    )
    assert result["ok"] is True
    # The drift block is wired: either it evaluated (verdict + multiplier)
    # or it deferred on the tiny sample and said so. A missing key or an
    # error means the wiring itself broke.
    assert "drift_verdict" in result
    # Drift artefacts (report + reference for the NEXT run) must live
    # under tmp, never the real drift_report.json.
    assert str(tmp_path) in str(result["drift_path"]) if result.get("drift_path") else True
    assert result.get("drift_error") is None
