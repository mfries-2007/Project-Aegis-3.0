"""Decay monitor + decision gate: rolling per-cell verdicts."""
import json

import pytest

from learning.decay_monitor import (
    MIN_CELL_TRADES,
    check_cell,
    check_records,
    load_latest,
    print_decay_report,
    save_decay_report,
)


def _rec(pnl, closed_at):
    return {"pnl": pnl, "closed_at": closed_at}


def test_low_sample_cell_refuses_verdict():
    verdict, detail = check_cell(
        [_rec(1.0, f"2026-09-{day:02d}") for day in range(1, MIN_CELL_TRADES)]
    )
    assert verdict == "LOW SAMPLE"
    assert "note" in detail


def test_sign_flip_is_fading():
    # Older slice positive, recent slice negative.
    records = [_rec(2.0, f"2026-08-{d:02d}") for d in range(1, 11)]
    records += [_rec(-2.0, f"2026-09-{d:02d}") for d in range(1, 8)]
    verdict, detail = check_cell(records)
    assert verdict == "FADING"
    assert detail["reference_expectancy"] > 0
    assert detail["recent_expectancy"] <= 0


def test_halving_is_watch():
    # Reference expectancy 2.0, recent 0.5 -> kept the sign, halved+.
    records = [_rec(2.0, f"2026-08-{d:02d}") for d in range(1, 11)]
    records += [_rec(0.5, f"2026-09-{d:02d}") for d in range(1, 8)]
    verdict, _ = check_cell(records)
    assert verdict == "WATCH"


def test_stable_and_improved():
    stable = [_rec(2.0, f"2026-08-{d:02d}") for d in range(1, 11)]
    stable += [_rec(1.8, f"2026-09-{d:02d}") for d in range(1, 8)]
    assert check_cell(stable)[0] == "STABLE"

    improved = [_rec(-2.0, f"2026-08-{d:02d}") for d in range(1, 11)]
    improved += [_rec(2.0, f"2026-09-{d:02d}") for d in range(1, 8)]
    assert check_cell(improved)[0] == "IMPROVED"


def test_records_sorts_internally_by_closed_at():
    # Shuffled input must produce the same verdict as chronological.
    chronological = [_rec(2.0, f"2026-08-{d:02d}") for d in range(1, 11)]
    chronological += [_rec(-2.0, f"2026-09-{d:02d}") for d in range(1, 8)]
    shuffled = list(reversed(chronological))
    assert check_cell(shuffled)[0] == "FADING"


def test_check_records_groups_cells_and_counts():
    fading = [_rec(2.0, f"2026-08-{d:02d}") for d in range(1, 11)]
    fading += [_rec(-2.0, f"2026-09-{d:02d}") for d in range(1, 8)]
    records = [
        {**r, "strategy": "FVG", "regime": "RANGING"} for r in fading
    ] + [
        {**r, "strategy": "Breakout", "regime": "TRENDING_BULL"}
        for r in fading
    ]
    report = check_records(records)
    assert report["evaluated"] is True
    assert set(report["cells"]) == {
        "FVG|RANGING|unknown",
        "Breakout|TRENDING_BULL|unknown",
    }
    assert report["summary"]["cells"] == 2
    assert len(report["fading"]) == 2
    # Cell entries carry the multiplier for the gate layer.
    assert report["cells"]["FVG|RANGING|unknown"]["multiplier"] == 0.85


def test_save_and_load_roundtrip(tmp_path):
    report = check_records(
        [
            {**_rec(2.0, "2026-08-01"), "strategy": "FVG", "regime": "R"},
            {**_rec(-2.0, "2026-09-01"), "strategy": "FVG", "regime": "R"},
        ]
    )
    path = save_decay_report(report, path=tmp_path / "decay.json")
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["latest"]["summary"]["cells"] == 1
    assert len(data["history"]) == 1
    # Second save appends to history, capped.
    save_decay_report(report, path=path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert len(data["history"]) == 2
    assert load_latest(path)["summary"]["cells"] == 1


def test_print_report_smoke(capsys):
    print_decay_report(
        {
            "summary": {"cells": 1},
            "fading": ["FVG|RANGING"],
            "watch": [],
            "cells": {
                "FVG|RANGING": {
                    "verdict": "FADING",
                    "reference_expectancy": 1.0,
                    "recent_expectancy": -0.5,
                    "reference_trades": 10,
                    "recent_trades": 5,
                }
            },
        }
    )
    out = capsys.readouterr().out
    assert "FADING" in out and "1 fading" in out


def test_decay_gate_fails_open(monkeypatch, tmp_path):
    """No report / no cell / small sample -> 1.0 with a reason."""
    import decision.decay_gate as gate

    monkeypatch.setattr(gate, "DECAY_REPORT_PATH", tmp_path / "none.json")
    gate._reset_cache()
    assert gate.evaluate("FVG", "RANGING")[0] == 1.0

    report = check_records(
        [
            {**_rec(2.0, "2026-08-01"), "strategy": "FVG", "regime": "RANGING"},
            {**_rec(-2.0, "2026-09-01"), "strategy": "FVG", "regime": "RANGING"},
        ]
    )
    path = tmp_path / "decay.json"
    save_decay_report(report, path=path)
    monkeypatch.setattr(gate, "DECAY_REPORT_PATH", path)
    gate._reset_cache()
    # Cell is LOW SAMPLE -> no penalty.
    mult, reason = gate.evaluate("FVG", "RANGING")
    assert mult == 1.0
    assert "LOW SAMPLE" in reason

    # A real FADING cell damps at 0.85.
    fading = [_rec(2.0, f"2026-08-{d:02d}") for d in range(1, 11)]
    fading += [_rec(-2.0, f"2026-09-{d:02d}") for d in range(1, 8)]
    report = check_records(
        [
            {**r, "strategy": "Breakout", "regime": "TRENDING_BULL"}
            for r in fading
        ]
    )
    save_decay_report(report, path=path)
    gate._reset_cache()
    mult, reason = gate.evaluate("Breakout", "TRENDING_BULL")
    assert mult == 0.85
    assert "fading" in reason.lower()


@pytest.mark.parametrize("payload", [None, 42, {"cells": "not-a-dict"}])
def test_decay_gate_never_raises(monkeypatch, tmp_path, payload):
    import decision.decay_gate as gate

    path = tmp_path / "decay.json"
    path.write_text(json.dumps(payload), encoding="utf-8")
    monkeypatch.setattr(gate, "DECAY_REPORT_PATH", path)
    gate._reset_cache()
    mult, reason = gate.evaluate("FVG", "RANGING")
    assert mult == 1.0
    assert reason
