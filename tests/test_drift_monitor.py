"""Drift monitor tests (overfit guard #2 — silent model death).

Locks in: PSI verdict bands, the outside-range catch (constant-feature
collapse), the low-sample deferral, the persisted report, and the
fail-open confidence multiplier.
"""

import json

import numpy as np
import pandas as pd
import pytest

from learning import drift_monitor


def _frame(rows=100, atr_shift=0.0, rsi_shift=0.0, seed=0):
    rng = np.random.default_rng(seed)
    frame = pd.DataFrame(
        {
            "closed_at": pd.date_range(
                "2026-09-01", periods=rows, freq="h", tz="UTC"
            ),
            "eligible": True,
            "rsi_14": rng.normal(50.0, 10.0, rows),
            "atr_pct": rng.normal(0.01, 0.002, rows),
        }
    )
    recent = slice(rows - 30, rows)
    frame.loc[recent, "atr_pct"] = frame.loc[recent, "atr_pct"] + atr_shift
    frame.loc[recent, "rsi_14"] = frame.loc[recent, "rsi_14"] + rsi_shift
    return frame


def test_stable_frame_reports_stable_and_unit_multiplier():
    report = drift_monitor.check_frame(_frame())
    assert report["evaluated"] is True
    assert report["verdict"] == "STABLE"
    assert report["confidence_multiplier"] == 1.0
    assert report["drifted"] == []
    assert report["recent_rows"] == 30
    assert report["reference_stats"]  # profiles persisted for reuse


def test_shifted_feature_is_drifted_with_penalty_multiplier():
    # +0.05 on a N(0.01, 0.002) feature: recent values sit entirely
    # outside the reference range.
    report = drift_monitor.check_frame(_frame(atr_shift=0.05))
    assert report["verdict"] == "DRIFTED"
    assert report["confidence_multiplier"] == 0.75
    assert "atr_pct" in report["drifted"]
    atr_row = next(
        row for row in report["features"] if row["feature"] == "atr_pct"
    )
    assert atr_row["outside_reference_range"] > 0.5


def test_moderate_shift_is_watch():
    # +0.004 (~2 reference sigmas): inside the range but clearly moved.
    report = drift_monitor.check_frame(_frame(atr_shift=0.004, seed=3))
    assert report["verdict"] in ("WATCH", "DRIFTED")
    assert report["confidence_multiplier"] in (0.75, 0.9)


def test_small_frame_defers_verdict():
    report = drift_monitor.check_frame(_frame(rows=20))
    assert report["evaluated"] is False
    assert report["confidence_multiplier"] is None
    assert "deferred" in report["note"]


def test_stored_reference_stats_are_used_when_given():
    first = drift_monitor.check_frame(_frame(seed=1))
    stored = first["reference_stats"]
    assert stored

    # Same distribution against the stored reference: still stable.
    again = drift_monitor.check_frame(
        _frame(seed=2), reference_stats=stored
    )
    assert again["verdict"] in ("STABLE", "WATCH")


def test_save_and_load_roundtrip(tmp_path):
    path = tmp_path / "drift.json"
    report = drift_monitor.check_frame(_frame())
    drift_monitor.save_drift_report(report, path=path)
    loaded = drift_monitor.load_latest(path=path)
    assert loaded["verdict"] == report["verdict"]

    second = drift_monitor.check_frame(_frame(atr_shift=0.05, seed=5))
    drift_monitor.save_drift_report(second, path=path)
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["latest"]["verdict"] == "DRIFTED"
    assert len(data["history"]) == 2


def test_confidence_multiplier_fails_open_without_report(tmp_path, monkeypatch):
    monkeypatch.setattr(
        drift_monitor, "DRIFT_REPORT_PATH", tmp_path / "missing.json"
    )
    assert drift_monitor.confidence_multiplier() == 1.0
