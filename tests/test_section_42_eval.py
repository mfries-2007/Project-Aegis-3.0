"""§4.2 evaluator: every line maps to PASS/FAIL/UNMEASURED, fail-closed.

The contract these tests pin:

* a complete, healthy export evaluates ELIGIBLE (positive control — the
  tool is not a FAIL machine);
* a missing stress block leaves lines 8/9 UNMEASURED and the cell
  NOT-ELIGIBLE, never PASS (absence of evidence is not a pass);
* any single FAIL makes the overall verdict FAIL, outranking
  UNMEASURED (the cell is refuted regardless of what else is unmeasured);
* max_drawdown is read as CURRENCY over starting_balance (line 6 is a
  fraction, not the raw figure — the 26.9-vs-20% confusion this pins);
* the sensitivity grid cannot resolve +-20% at 0.5 steps, so the tool
  widens to the nearest +-25% bracket and says so in the detail;
* a DSR priced at grid trials while the registry holds more trials is
  RECOMPUTED at the registry's true count on the export's verified
  window — and stays UNMEASURED when that recompute cannot be done
  (the softer grid-trials bar is never silently reused).
"""

from __future__ import annotations

import json  # noqa: F401 - used by the sidecar fixtures below

from tools.section_42_eval import (
    evaluate_export,
    overall,
    _line,  # noqa: F401 - import guard: the helper is part of the contract
)


def _cells(n_bull=60, n_bear=40):
    names = ("TRENDING_BULL", "TRENDING_BEAR", "RANGING_LOW_VOL",
             "RANGING_HIGH_VOL", "VOLATILE", "TRANSITION")
    counts = {names[0]: n_bull, names[1]: n_bear}
    return {
        name: {"n": counts.get(name, 0), "labelled": name in counts}
        for name in names
    }


def _healthy_export(**overrides):
    export = {
        "symbol": "TESTUSD",
        "mode": "SWING",
        "summary": {
            "total_trades": 120,
            "average_r": 0.20,
            "profit_factor": 1.30,
            "wins": 85,
            "max_drawdown": 10.0,
            "starting_balance": 100.0,
        },
        "research": {
            "bootstrap": {
                "ci_lower": 0.05,
                "prob_expectancy_leq_zero": 0.10,
            },
            "sensitivity": {
                "cells": [
                    {"atr_mult": a, "tp_r": t, "pnl": 1.0, "trades": 10}
                    for a in (1.5, 2.0, 2.5)
                    for t in (1.5, 2.0, 2.5)
                ],
                "stability_share": 1.0,
                "best_cell_dsr": {"trials": 42, "verdict": "EDGE ESTABLISHED"},
            },
        },
        "condition_matrix": {
            "cells": _cells(),
            "coverage": {"tested": ["TRENDING_BULL", "TRENDING_BEAR"]},
            "landmine": {"failed": False, "breaches": []},
        },
        "stress_42": {"fees_x1_5_pf": 1.10, "delay_1_candle_pf": 1.05},
    }
    export.update(overrides)
    return export


def _by_line(lines, number):
    matches = [line for line in lines if line["line"] == number]
    assert len(matches) == 1, f"line {number} evaluated {len(matches)}x"
    return matches[0]


def test_healthy_export_is_eligible():
    lines = evaluate_export(_healthy_export(), trials=42)
    assert overall(lines) == "ELIGIBLE"
    assert all(line["status"] == "PASS" for line in lines), [
        (line["line"], line["status"], line["detail"])
        for line in lines if line["status"] != "PASS"
    ]


def test_line_1_keeps_the_in_sample_caveat_even_when_passing():
    lines = evaluate_export(_healthy_export(), trials=42)
    first = _by_line(lines, 1)
    assert first["status"] == "PASS"
    assert "in-sample construction" in first["detail"]


def test_missing_stress_block_is_unmeasured_not_passed():
    export = _healthy_export()
    del export["stress_42"]
    lines = evaluate_export(export, trials=42)
    assert _by_line(lines, 8)["status"] == "UNMEASURED"
    assert _by_line(lines, 9)["status"] == "UNMEASURED"
    assert overall(lines) == "NOT-ELIGIBLE (unmeasured)"


def test_single_fail_outranks_unmeasured():
    export = _healthy_export()
    del export["stress_42"]                 # lines 8/9 UNMEASURED
    export["summary"]["profit_factor"] = 0.9  # line 3 FAIL
    lines = evaluate_export(export, trials=42)
    assert _by_line(lines, 3)["status"] == "FAIL"
    assert overall(lines) == "FAIL"


def test_drawdown_is_a_fraction_of_starting_balance():
    export = _healthy_export()
    export["summary"]["max_drawdown"] = 26.9025
    export["summary"]["starting_balance"] = 100.0
    lines = evaluate_export(export, trials=42)
    sixth = _by_line(lines, 6)
    assert sixth["status"] == "FAIL"
    assert "26.90%" in sixth["detail"]

    # The SAME currency figure against a larger balance is still a fail
    # when the fraction clears the bar — the raw number never decides.
    export["summary"]["starting_balance"] = 50.0   # 53.8% of balance
    lines = evaluate_export(export, trials=42)
    assert _by_line(lines, 6)["status"] == "FAIL"

    # A figure that genuinely clears 20% passes.
    export["summary"]["max_drawdown"] = 5.0        # 5.0/50 = 10%
    lines = evaluate_export(export, trials=42)
    sixth = _by_line(lines, 6)
    assert sixth["status"] == "PASS"
    assert "10.00%" in sixth["detail"]


def test_landmine_breach_fails_line_7():
    export = _healthy_export()
    export["condition_matrix"]["landmine"] = {
        "failed": True,
        "breaches": ["VOLATILE n=25 expectancy -0.42R"],
        "expectancy_floor": -0.15,
        "min_trades": 20,
    }
    lines = evaluate_export(export, trials=42)
    assert _by_line(lines, 7)["status"] == "FAIL"
    assert "VOLATILE" in _by_line(lines, 7)["detail"]


def test_untested_condition_with_trades_below_bar_fails_line_1():
    # RANGING_LOW_VOL is marked tested but carries 0 trades.
    export = _healthy_export()
    export["condition_matrix"]["coverage"]["tested"] = [
        "TRENDING_BULL", "TRENDING_BEAR", "RANGING_LOW_VOL",
    ]
    lines = evaluate_export(export, trials=42)
    first = _by_line(lines, 1)
    assert first["status"] == "FAIL"
    assert "RANGING_LOW_VOL n=0" in first["detail"]


def test_sensitivity_grid_widens_to_25pct_and_says_so():
    # A 0.5-stepped grid cannot resolve +-20% around 2.0 (only the
    # centre cell lies inside), so the tool must widen and label it.
    lines = evaluate_export(_healthy_export(), trials=42)
    tenth = _by_line(lines, 10)
    assert tenth["status"] == "PASS"          # all bracket cells pnl=+1
    assert "+-25%" in tenth["detail"]
    assert "grid steps 0.5" in tenth["detail"]

    # A losing cell inside the widened bracket must fail the line.
    export = _healthy_export()
    for cell in export["research"]["sensitivity"]["cells"]:
        if cell["atr_mult"] == 2.5 and cell["tp_r"] == 2.0:
            cell["pnl"] = -1.09
    lines = evaluate_export(export, trials=42)
    assert _by_line(lines, 10)["status"] == "FAIL"


def test_dsr_priced_at_grid_trials_is_unmeasured_against_a_larger_registry():
    lines = evaluate_export(_healthy_export(), trials=136)  # registry = 136
    eleventh = _by_line(lines, 11)
    assert eleventh["status"] == "UNMEASURED"
    assert "trials=42" in eleventh["detail"]
    assert "136" in eleventh["detail"]


def test_dsr_at_true_registry_trials_can_pass_or_fail_on_the_proxy():
    export = _healthy_export()
    export["research"]["sensitivity"]["best_cell_dsr"]["trials"] = 136
    # 85/120 wins at 136 trials: best-of-N chance probability is tiny.
    lines = evaluate_export(export, trials=136)
    assert _by_line(lines, 11)["status"] == "PASS"

    # The REAL surviving verdict vocabulary must also pass: a check
    # written only around "ESTABLISHED" failed "SURVIVES" verdicts.
    export["research"]["sensitivity"]["best_cell_dsr"]["verdict"] = (
        "EDGE SURVIVES DEFLATION")
    lines = evaluate_export(export, trials=136)
    assert _by_line(lines, 11)["status"] == "PASS"

    # A DSR verdict of EDGE NOT ESTABLISHED fails even with a good proxy.
    export["research"]["sensitivity"]["best_cell_dsr"]["verdict"] = (
        "EDGE NOT ESTABLISHED")
    lines = evaluate_export(export, trials=136)
    assert _by_line(lines, 11)["status"] == "FAIL"


# ---------------------------------------------------------------------
# Line 11 RECOMPUTE (2026-10-20): when the grid's DSR is priced at its
# own cell count, the line reruns the best cell on the verified window
# and deflates at the registry's true count — or stays UNMEASURED.
# ---------------------------------------------------------------------

def _export_with_best_cell():
    export = _healthy_export()
    export["research"]["sensitivity"]["best_cell"] = {
        "atr_mult": 2.0, "tp_r": 2.0,
    }
    # The recompute needs the grid's per-cell Sharpes as its
    # dispersion sample; the base fixture carries none.
    for index, cell in enumerate(
            export["research"]["sensitivity"]["cells"]):
        cell["sharpe_per_trade"] = round(0.05 * index - 0.2, 4)
    return export


def test_recompute_prices_sr0_at_the_registry_count(monkeypatch):
    import backtesting.sensitivity as sensitivity

    def fake_run_cell(candles, symbol, lots, atr_mult, tp_r,
                      fast=None, slow=None):
        # 30 trades with a strong, non-degenerate edge.
        return [0.5 + 0.02 * (i % 5) for i in range(30)]

    monkeypatch.setattr(sensitivity, "_run_cell", fake_run_cell)
    from tools.section_42_eval import _recompute_dsr_at_registry

    export = _export_with_best_cell()
    wide, why = _recompute_dsr_at_registry(export, 136, candles=[{}])
    assert why is None
    assert wide["trials"] == 136
    assert wide["grid_trials_observed"] == 9
    assert wide["recomputed"] is True
    assert wide["verdict"] == "EDGE SURVIVES DEFLATION"

    # The SAME dispersion deflated at the grid's own 9 trials must be
    # the softer bar — the whole point of the recompute.
    narrow, _ = _recompute_dsr_at_registry(export, 9, candles=[{}])
    assert wide["sr0_expected_max"] > narrow["sr0_expected_max"]


def test_recompute_refuses_a_degenerate_or_thin_rerun(monkeypatch):
    import backtesting.sensitivity as sensitivity
    from tools.section_42_eval import _recompute_dsr_at_registry

    export = _export_with_best_cell()

    monkeypatch.setattr(
        sensitivity, "_run_cell",
        lambda *args, **kwargs: [0.3] * 30,   # zero variance
    )
    dsr, why = _recompute_dsr_at_registry(export, 136, candles=[{}])
    assert dsr is None and "zero variance" in why

    monkeypatch.setattr(
        sensitivity, "_run_cell",
        lambda *args, **kwargs: [0.3, 0.4, 0.2, 0.5, 0.1],  # 5 trades
    )
    dsr, why = _recompute_dsr_at_registry(export, 136, candles=[{}])
    assert dsr is None and "only 5 trades" in why


def test_line_11_uses_a_successful_recompute_and_says_so(monkeypatch):
    import tools.section_42_eval as evaluator

    def fake_recompute(export, trials, candles=None):
        return {
            "sufficient": True,
            "observations": 30,
            "sharpe_per_trade": 0.4,
            "trials": trials,
            "sr0_expected_max": 0.31,
            "prob_true_sharpe_above_sr0": 0.97,
            "verdict": "EDGE SURVIVES DEFLATION",
            "recomputed": True,
            "grid_trials_observed": 9,
        }, None

    monkeypatch.setattr(evaluator, "_recompute_dsr_at_registry",
                        fake_recompute)

    export = _export_with_best_cell()  # best_cell_dsr priced at 9 grid
    lines = evaluate_export(export, trials=136)
    eleventh = _by_line(lines, 11)
    assert eleventh["status"] == "PASS"
    assert "recomputed at registry trials=136" in eleventh["detail"]
    assert "9 cells" in eleventh["detail"]

    # A recompute that lands on EDGE NOT ESTABLISHED still fails.
    def failing_recompute(export, trials, candles=None):
        result, _ = fake_recompute(export, trials)
        result["verdict"] = "EDGE NOT ESTABLISHED"
        return result, None

    monkeypatch.setattr(evaluator, "_recompute_dsr_at_registry",
                        failing_recompute)
    lines = evaluate_export(export, trials=136)
    assert _by_line(lines, 11)["status"] == "FAIL"


# ---------------------------------------------------------------------
# The stress sidecar (tools.stress_42) feeding lines 8/9.
# ---------------------------------------------------------------------

def _export_for_sidecar():
    export = _healthy_export()
    export.pop("stress_42")
    export["dataset_manifest"] = {
        "symbol": "TESTUSD",
        "candle_hash": "abc123",
        "candle_count": 10,
    }
    return export


def _write_sidecar(path, **overrides):
    from tools.stress_42 import sidecar_path

    payload = {
        "candle_hash": "abc123",
        "candle_count": 10,
        "baseline_matches_export": True,
        "stress_42": {"fees_x1_5_pf": 1.10, "delay_1_candle_pf": 1.05},
    }
    payload.update(overrides)
    sidecar_path(path).write_text(json.dumps(payload), encoding="utf-8")


def test_sidecar_merges_when_window_and_baseline_check_out(tmp_path):
    from tools.section_42_eval import _merge_stress_sidecar

    export = _export_for_sidecar()
    path = tmp_path / "cell.json"
    _write_sidecar(path)
    note = _merge_stress_sidecar(export, path)
    assert note is None
    assert export["stress_42"] == {
        "fees_x1_5_pf": 1.10, "delay_1_candle_pf": 1.05,
    }
    lines = evaluate_export(export, trials=42)
    assert _by_line(lines, 8)["status"] == "PASS"
    assert _by_line(lines, 9)["status"] == "PASS"
    assert "hash-verified window" in _by_line(lines, 8)["detail"]


def test_missing_sidecar_leaves_lines_unmeasured_with_the_action(tmp_path):
    from tools.section_42_eval import _merge_stress_sidecar

    export = _export_for_sidecar()
    note = _merge_stress_sidecar(export, tmp_path / "cell.json")
    assert "run tools.stress_42" in note
    lines = evaluate_export(export, trials=42, stress_note=note)
    assert _by_line(lines, 8)["status"] == "UNMEASURED"
    assert "run tools.stress_42" in _by_line(lines, 8)["detail"]


def test_stale_sidecar_from_another_window_is_refused(tmp_path):
    from tools.section_42_eval import _merge_stress_sidecar

    export = _export_for_sidecar()
    path = tmp_path / "cell.json"
    _write_sidecar(path, candle_hash="different-window")
    note = _merge_stress_sidecar(export, path)
    assert "stale sidecar" in note
    assert "stress_42" not in export


def test_unmeasured_sidecar_carries_its_failure_reason(tmp_path):
    from tools.section_42_eval import _merge_stress_sidecar

    export = _export_for_sidecar()
    path = tmp_path / "cell.json"
    _write_sidecar(
        path,
        stress_42=None,
        baseline_matches_export=False,
        failure="baseline rerun PF=0.80 does not reproduce PF=1.30",
    )
    note = _merge_stress_sidecar(export, path)
    assert "unmeasured" in note
    assert "does not reproduce" in note
    assert "stress_42" not in export


def test_exports_own_stress_block_wins_over_the_sidecar(tmp_path):
    from tools.section_42_eval import _merge_stress_sidecar

    export = _export_for_sidecar()
    export["stress_42"] = {"fees_x1_5_pf": 9.99, "delay_1_candle_pf": 9.99}
    path = tmp_path / "cell.json"
    _write_sidecar(path)  # would merge 1.10/1.05 if allowed
    note = _merge_stress_sidecar(export, path)
    assert note is None
    assert export["stress_42"]["fees_x1_5_pf"] == 9.99
