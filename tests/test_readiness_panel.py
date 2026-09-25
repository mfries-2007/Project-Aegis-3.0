"""Phase 15 readiness scorecard: builder purity and panel render contract.

The scorecard's gate math has one owner (tools/readiness_scorecard.py);
the CLI prints it and the analytics panel renders it from the same
snapshot. These tests pin that contract so the two can never drift.
"""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.services.phase_analytics_service import build_phase_report
from tools.readiness_scorecard import build_scorecard


def test_scorecard_snapshot_shape():
    snap = build_scorecard()
    assert set(snap) == {
        "rows", "rate", "cells", "model", "uptime", "rounds", "eta_weeks",
    }
    assert isinstance(snap["rows"], int) and snap["rows"] >= 0
    if snap["rate"] is not None:
        assert snap["rate"] > 0
    if snap["eta_weeks"] is not None:
        assert snap["eta_weeks"] >= 0


def test_phase15_report_uses_snapshot_not_stdout(capsys):
    report = build_phase_report(15)
    assert "error" not in report, report
    # The GUI builder must not print the CLI text report on refresh.
    assert capsys.readouterr().out == ""
    assert set(report) == {
        "rows", "rate", "cells", "model", "uptime", "rounds", "eta_weeks",
    }


def test_panel_renders_phase15_with_eta():
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    from app.widgets.terminal.analytics_panel import AnalyticsPanel

    assert app is not None
    panel = AnalyticsPanel()
    html = panel._render(15, build_phase_report(15))
    assert "Phase 15" in html
    assert "ETA TO MICRO-LIVE" in html
    # Every gate row carries a status cell.
    assert html.count("MET</td>") + html.count("OPEN</td>") >= 6
