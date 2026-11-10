"""tools.stress_42: the sidecar writer behind §4.2 lines 8/9.

The engine runs themselves are pinned by tests/test_backtest_stress.py
and exercised for real by `python -m tools.stress_42 --all`; these
tests drive the tool's OWN logic with injected fake passes:

* the sidecar's `stress_42` block exists ONLY when the baseline rerun
  reproduced the export's profit factor (the gate that keeps drifted
  code from masquerading as this cell's evidence);
* a window that cannot be reconstructed writes a sidecar whose
  failure is explicit and whose stress_42 block is absent;
* the sidecar file lands beside the export with the exact name the
  evaluator merges back.
"""

import json

import pytest

from tools.stress_42 import (
    _pass_summary,
    build_sidecar,
    sidecar_path,
    stress_export,
)


def _export(pf=1.30, trades=120):
    return {
        "symbol": "TESTUSD",
        "mode": "SWING",
        "experiment_id": "exp123",
        "summary": {
            "profit_factor": pf,
            "total_trades": trades,
            "starting_balance": 100.0,
        },
        "dataset_manifest": {"candle_count": 10, "candle_hash": "abc"},
    }


def _passes(baseline_pf=1.30):
    return {
        "baseline": {
            "profit_factor": baseline_pf, "total_trades": 120,
            "net_pnl": 1.0, "wins": 70, "losses": 50,
            "engine_stress": {"active": False},
        },
        "fees_x1_5_slippage_1t": {
            "profit_factor": 1.08, "total_trades": 120,
            "engine_stress": {"fee_multiplier": 1.5, "slippage_ticks": 1,
                              "signal_delay": 0, "active": True},
        },
        "delay_1_candle": {
            "profit_factor": 1.02, "total_trades": 118,
            "engine_stress": {"fee_multiplier": 1.0, "slippage_ticks": 0,
                              "signal_delay": 1, "active": True},
        },
    }


def test_sidecar_path_naming():
    assert sidecar_path("data/backtests/XRPUSD_SWING_latest.json").name == (
        "XRPUSD_SWING_latest.stress_42.json"
    )


def test_build_sidecar_attaches_stress_block_when_baseline_matches():
    sidecar = build_sidecar(_export(), "cell.json", _passes())
    assert sidecar["baseline_matches_export"] is True
    assert sidecar["stress_42"] == {
        "fees_x1_5_pf": 1.08, "delay_1_candle_pf": 1.02,
    }
    assert sidecar["candle_hash"] == "abc"
    assert sidecar["export_profit_factor"] == 1.30
    # The three honesty notes travel with every sidecar.
    assert any("fee wall" in note for note in sidecar["notes"])


def test_build_sidecar_refuses_a_drifted_baseline():
    # Baseline rerun says 1.10, export says 1.30: code drifted.
    sidecar = build_sidecar(_export(), "cell.json", _passes(baseline_pf=1.10))
    assert sidecar["baseline_matches_export"] is False
    assert "stress_42" not in sidecar
    assert "does not reproduce" in sidecar["failure"]
    # The numbers are still recorded — evidence of the drift itself.
    assert sidecar["fees_x1_5_slippage_1t"]["profit_factor"] == 1.08


def test_pf_comparison_is_at_export_precision():
    # Exports round profit_factor to 4dp; 1.29996 rounds to 1.30 and
    # must count as a reproduction, not a drift.
    sidecar = build_sidecar(_export(), "cell.json",
                            _passes(baseline_pf=1.29996))
    assert sidecar["baseline_matches_export"] is True


def test_missing_export_pf_can_never_match():
    export = _export()
    del export["summary"]["profit_factor"]
    sidecar = build_sidecar(export, "cell.json", _passes())
    assert sidecar["baseline_matches_export"] is False


def test_pass_summary_maps_report_and_engine_fields():
    run_result = {
        "report": {"profit_factor": 1.2, "total_trades": 5, "net_pnl": 0.1,
                   "wins": 3, "losses": 2, "extra": "ignored"},
        "result": {"stress": {"active": True}},
    }
    summary = _pass_summary(run_result)
    assert summary["profit_factor"] == 1.2
    assert summary["total_trades"] == 5
    assert summary["engine_stress"] == {"active": True}
    assert "extra" not in summary


def test_stress_export_writes_the_sidecar_beside_the_export(
        tmp_path, monkeypatch):
    import tools.stress_42 as tool

    export_path = tmp_path / "cell.json"
    export_path.write_text(json.dumps(_export()), encoding="utf-8")

    monkeypatch.setattr(
        tool, "load_export_window",
        lambda export, **kw: ([{"time": 1}], None),
    )
    monkeypatch.setattr(
        tool, "run_stress_passes",
        lambda export, candles: (_passes(), None),
    )

    sidecar, measured = stress_export(export_path)
    assert measured is True
    written = json.loads(
        sidecar_path(export_path).read_text(encoding="utf-8"))
    assert written["stress_42"]["fees_x1_5_pf"] == 1.08
    assert sidecar["export"] == "cell.json"


def test_stress_export_window_failure_writes_no_stress_block(
        tmp_path, monkeypatch):
    import tools.stress_42 as tool

    # No dataset_manifest: the window check fails before any DB touch.
    export_path = tmp_path / "cell.json"
    export_path.write_text(json.dumps({"symbol": "TESTUSD"}), encoding="utf-8")

    sidecar, measured = stress_export(export_path)
    assert measured is False
    assert "stress_42" not in sidecar
    assert "window not reconstructable" in sidecar["failure"]
    # And it was still written, so the operator sees WHY lines 8/9
    # are unmeasured instead of wondering whether the tool ran.
    written = json.loads(
        sidecar_path(export_path).read_text(encoding="utf-8"))
    assert "window not reconstructable" in written["failure"]


def test_stress_export_drifted_baseline_is_reported_unmeasured(
        tmp_path, monkeypatch):
    import tools.stress_42 as tool

    export_path = tmp_path / "cell.json"
    export_path.write_text(json.dumps(_export()), encoding="utf-8")
    monkeypatch.setattr(
        tool, "load_export_window",
        lambda export, **kw: ([{"time": 1}], None),
    )
    monkeypatch.setattr(
        tool, "run_stress_passes",
        lambda export, candles: (_passes(baseline_pf=0.42), None),
    )

    sidecar, measured = stress_export(export_path)
    assert measured is False
    assert "stress_42" not in sidecar
    assert "does not reproduce" in sidecar["failure"]


def test_stress_export_reports_an_archive_that_cannot_answer(
        tmp_path, monkeypatch):
    # A window failure at the ARCHIVE level (identity present, bars
    # missing) surfaces the reason verbatim in the sidecar.
    import tools.stress_42 as tool

    export_path = tmp_path / "cell.json"
    export_path.write_text(
        json.dumps({"symbol": "X", "dataset_manifest": {
            "candle_count": 5, "candle_hash": "h", "symbol": "X"}}),
        encoding="utf-8",
    )
    monkeypatch.setattr(
        tool, "load_export_window",
        lambda export, **kw: (None, "archive has no bars"),
    )

    sidecar, measured = stress_export(export_path)
    assert measured is False
    assert "archive has no bars" in sidecar["failure"]
