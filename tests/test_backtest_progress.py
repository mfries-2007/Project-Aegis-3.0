"""Tests: backtest progress tracker, status tool, slim decisions, lookback."""

import json

from backtesting.backtest_engine import (
    LOOKBACK_CANDLES,
    BacktestEngine,
    _slim_decision,
)
from backtesting.progress import (
    ProgressTracker,
    load_progress_files,
)


# ---------------------------------------------------------------
# Slim decisions
# ---------------------------------------------------------------


def test_slim_decision_drops_analysis_but_keeps_scalars():
    decision = {
        "side": "BUY",
        "confidence": 72,
        "market_state": {"state": "EXPANSION"},
        "analysis": {"candles": [1, 2, 3], "trend": "BULL"},
    }
    slim = _slim_decision(decision)
    assert slim["side"] == "BUY"
    assert slim["confidence"] == 72
    assert slim["market_state"] == {"state": "EXPANSION"}
    assert "analysis" not in slim
    # Original untouched
    assert "analysis" in decision


def test_slim_decision_passes_through_non_dict():
    assert _slim_decision(None) is None


def test_lookback_window_is_bounded():
    assert 0 < LOOKBACK_CANDLES < 5000


# ---------------------------------------------------------------
# Progress tracker
# ---------------------------------------------------------------


def test_tracker_writes_and_finishes(tmp_path, monkeypatch):
    from backtesting import progress as progress_module
    from backtesting import dated_export as dated_module

    monkeypatch.setattr(progress_module, "PROGRESS_DIR", tmp_path)
    # Tracker paths come from the round folder; pin that tree too.
    monkeypatch.setattr(dated_module, "PROGRESS_ROOT", tmp_path)
    monkeypatch.setattr(
        dated_module, "OUTPUT_ROOT", tmp_path / "rounds"
    )
    monkeypatch.setattr(
        dated_module, "ROUND_STATE", tmp_path / "rounds" / ".state.json"
    )
    monkeypatch.setattr(
        dated_module, "RUNNER_LOCK", tmp_path / "round.lock"
    )
    tracker = ProgressTracker("BTCUSD", "SWING", pid=4242)
    tracker.update(analyzed=1, total=1000, trades=0, balance=50.0)
    tracker.update(analyzed=400, total=1000, trades=3, balance=51.5)
    entries = _load(tmp_path)
    assert entries, "progress file must exist after update"
    entry = entries[-1]
    assert entry["symbol"] == "BTCUSD"
    assert entry["mode"] == "SWING"
    assert entry["status"] == "running"
    assert entry["analyzed"] == 400
    assert entry["percent"] == 40.0
    assert entry["trades"] == 3

    tracker.finish(trades=5, balance=52.0)
    entries = _load(tmp_path)
    assert entries[-1]["status"] == "complete"


def test_tracker_fail_records_error(tmp_path, monkeypatch):
    from backtesting import dated_export as dated_module

    monkeypatch.setattr(dated_module, "OUTPUT_ROOT", tmp_path / "rounds")
    monkeypatch.setattr(
        dated_module, "ROUND_STATE", tmp_path / "rounds" / ".state.json"
    )
    tracker = ProgressTracker("ETHUSD", "SCALP", pid=77)
    tracker.path = tmp_path / "77.json"
    tracker.fail("MemoryError: boom")
    data = json.loads((tmp_path / "77.json").read_text(encoding="utf-8"))
    assert data["status"] == "failed"
    assert "MemoryError" in data["error"]


def test_update_is_throttled(tmp_path, monkeypatch):
    from backtesting import dated_export as dated_module

    monkeypatch.setattr(dated_module, "OUTPUT_ROOT", tmp_path / "rounds")
    monkeypatch.setattr(
        dated_module, "ROUND_STATE", tmp_path / "rounds" / ".state.json"
    )
    tracker = ProgressTracker("BTCUSD", "SCALP", pid=99)
    tracker.path = tmp_path / "99.json"
    writes = {"n": 0}

    original = tracker._write

    def counting(**kwargs):
        writes["n"] += 1
        try:
            return original(**kwargs)
        finally:
            pass

    tracker._write = counting
    for i in range(1, 100):
        tracker.update(analyzed=i, total=1000)
    # Throttle: candle 1 always writes, the rest wait for the 1s window
    assert writes["n"] < 100


def _load(directory):
    entries = []
    # Round-folder layout (<round folder>/<pid>.json); rglob also
    # tolerates legacy flat files and old dated subfolders.
    for path in directory.rglob("*.json"):
        data = json.loads(path.read_text(encoding="utf-8"))
        data["path"] = str(path)
        entries.append(data)
    entries.sort(key=lambda entry: entry.get("updated_at", ""))
    return entries


# ---------------------------------------------------------------
# Engine integration (small synthetic candles, no network)
# ---------------------------------------------------------------


class _FakeAnalysis:
    """Minimal analysis stand-in: always WAIT, no trades."""

    def __init__(self):
        self.decision = type(
            "Decision", (), {"trade_manager": type("TM", (), {"active_trade": None})()}
        )()

    def timeframe_summary(self, candles, timeframe, symbol=None, indicator_data=None):
        # 2026-09-20: the engine passes indicator_data= (the numpy
        # HTF kernel result); the fake must accept it to stay in
        # sync with the real service signature.

        return {"trend": "FLAT"}

    def analyze(self, candles, **kwargs):
        return {
            "indicators": {"rsi14": 50},
            "decision": {
                "side": "WAIT",
                "valid": False,
                "market_state": {"state": "RANGING"},
                "analysis": {"candles": candles},
            },
        }


def test_engine_run_records_progress_and_slim_decisions():
    candles = [
        {
            "time": 1700000000 + i * 60,
            "open": 100,
            "high": 101,
            "low": 99,
            "close": 100,
            "volume": 1,
        }
        for i in range(1200)
    ]
    engine = BacktestEngine(_FakeAnalysis())

    seen = {}

    class _Tracker:
        def update(self, analyzed, total=None, trades=0, balance=None):
            seen["analyzed"] = analyzed
            seen["total"] = total

        def finish(self, trades=0, balance=None):
            seen["finished"] = True

    result = engine.run(
        candles, balance=50, symbol="BTCUSD", progress=_Tracker()
    )
    assert seen.get("finished") is True
    assert seen.get("total") == 1100
    assert result["decisions"], "decisions recorded"
    snapshot = result["decisions"][-1]
    assert "analysis" not in snapshot["decision"]


def test_engine_visible_window_is_bounded():
    engine = BacktestEngine(_FakeAnalysis())
    candles = [
        {"time": i * 60, "open": 1, "high": 2, "low": 0.5, "close": 1}
        for i in range(LOOKBACK_CANDLES + 500)
    ]
    captured = {}

    def fake_analyze(candles_arg, **kwargs):
        captured["len"] = len(candles_arg)
        return {
            "indicators": {},
            "decision": {
                "side": "WAIT",
                "valid": False,
            },
        }

    engine.analysis.analyze = fake_analyze
    engine.run(candles, balance=50, symbol="BTCUSD")
    assert captured["len"] <= LOOKBACK_CANDLES
