"""
The ML advisor section of the analytics panel, rendered offscreen.

The panel is the only place the ML layer is visible while the bot runs.
Every figure it prints came from `learning/advisor_state.py`, which means
a rendering bug is indistinguishable from a reporting bug: if the panel
says STABLE when the data says unmeasured, the operator has no way to
learn otherwise.

So these tests drive the real widget through the real HTML path, with
`core.paths.DATA_DIR` pointed at synthetic journals. They do not read the
live corpus -- a panel test that depends on 23MB of real history passes or
fails according to whether the bot happened to trade this morning.
"""

import json
import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.widgets.terminal import analytics_panel  # noqa: E402


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8"
    )
    return path


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def _advice(verdict="no_evidence", multiplier=1.0, trusted=False,
            probability=None):
    return {
        "time": "2026-10-04T00:00:00+00:00", "symbol": "BTCUSD",
        "strategy": "BTC Swing", "side": "BUY", "regime": "TRENDING_BULL",
        "verdict": verdict, "model_trusted": trusted,
        "probability": probability, "multiplier": multiplier,
        "basis": "strategy+side", "matches": 40, "expectancy_r": 0.3,
    }


def _trade():
    return {
        "timestamp": "2026-10-04T01:00:00+00:00", "symbol": "BTCUSD",
        "strategy": "BTC Swing", "recommendation": "BUY",
        "market_regime": "TRENDING_BULL", "outcome": "WIN",
        "realized_pnl": 1.0, "record_id": "r1",
    }


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Point the whole app at a synthetic data tree."""
    import core.paths

    root = tmp_path / "data"
    (root / "learning").mkdir(parents=True)
    (root / "journal").mkdir(parents=True)
    monkeypatch.setattr(core.paths, "DATA_DIR", root)
    return root


@pytest.fixture
def render():
    """Real widget, offscreen. Returns the section renderer."""
    from app.widgets.terminal.analytics_panel import AnalyticsPanel
    from PySide6.QtWidgets import QApplication

    app = QApplication.instance() or QApplication([])
    assert app is not None
    panel = AnalyticsPanel()
    theme = analytics_panel.ui_theme.theme()
    return lambda: panel._render_advisory_state(theme)


def test_section_renders_without_a_journal(data_dir, render):
    """No advisories yet is a normal first-run state, not an error."""
    out = render()
    assert "No advisory journal yet." in out
    assert "NEVER ADVISED" not in out


def test_never_advised_is_the_headline(data_dir, render):
    _write(data_dir / "learning" / "advisories.jsonl",
           [_advice() for _ in range(40)])
    _write(data_dir / "journal" / "trades.jsonl",
           [_trade() for _ in range(30)])
    out = render()
    assert "NEVER ADVISED" in out
    assert "Advisories recorded" in out
    assert "Moved a multiplier" in out
    assert "0 of 40" in out, (
        "the panel hid how many rows the model actually moved"
    )


def test_a_speaking_model_loses_the_never_advised_banner(data_dir, render):
    _write(data_dir / "learning" / "advisories.jsonl",
           [_advice(verdict="favour", multiplier=0.6, trusted=True,
                    probability=0.71)])
    out = render()
    assert "NEVER ADVISED" not in out
    assert "100.0% trusted" in out
    assert "1 of 1" in out


def test_verdict_histogram_is_shown(data_dir, render):
    _write(data_dir / "learning" / "advisories.jsonl",
           [_advice(verdict="no_evidence") for _ in range(9)]
           + [_advice(verdict="insufficient_evidence") for _ in range(2)])
    out = render()
    assert "no_evidence 9" in out
    assert "insufficient_evidence 2" in out


def test_drifted_features_are_named(data_dir, render):
    """DRIFTED with no feature list is an alarm the operator cannot
    action. The real report stores the drifted feature NAMES."""
    _write(data_dir / "learning" / "advisories.jsonl", [_advice()])
    _write_json(data_dir / "learning" / "drift_report.json", {"latest": {
        "drifted": ["tp_distance_atr", "stop_distance_atr"],
        "confidence_multiplier": 0.75, "eligible_rows": 46,
        "evaluated": True,
    }})
    out = render()
    assert "DRIFTED" in out
    assert "stop_distance_atr" in out
    assert "tp_distance_atr" in out
    assert "0.75" in out
    assert "46 rows" in out


def test_stable_drift_is_reported_stable(data_dir, render):
    _write(data_dir / "learning" / "advisories.jsonl", [_advice()])
    _write_json(data_dir / "learning" / "drift_report.json", {"latest": {
        "drifted": [], "evaluated": True,
    }})
    out = render()
    assert "STABLE" in out
    assert "NOT MEASURED" not in out


def test_unmeasured_drift_never_reads_as_stable(data_dir, render):
    """The distinction this whole section exists for."""
    _write(data_dir / "learning" / "advisories.jsonl", [_advice()])
    out = render()
    assert "NOT MEASURED" in out
    assert "STABLE" not in out


def test_unevaluated_drift_is_not_reported_as_stable(data_dir, render):
    _write(data_dir / "learning" / "advisories.jsonl", [_advice()])
    _write_json(data_dir / "learning" / "drift_report.json", {"latest": {
        "drifted": [], "evaluated": False,
    }})
    out = render()
    assert "NOT MEASURED" in out
    assert "STABLE" not in out


def test_a_damaged_journal_never_crashes_the_panel(data_dir, render,
                                                    monkeypatch):
    """A panel must not take the terminal down because a JSON file is
    half-written."""
    from learning import advisor_state

    def boom():
        raise OSError("journal locked by another process")

    monkeypatch.setattr(advisor_state, "advisory_state", boom)
    out = render()
    assert "ML layer state unavailable." in out


def test_a_missing_learning_module_degrades_to_nothing(render, monkeypatch):
    """Import failure must produce NO html, not an error string -- a
    learning/ that failed to import has said nothing about the model."""
    import builtins

    real_import = builtins.__import__

    def blocked(name, *args, **kwargs):
        if name == "learning.advisor_state":
            raise ImportError("no learning layer")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", blocked)
    assert render() == ""


def test_wired_into_phase_16(data_dir):
    """The section has to be reachable from the panel a user opens. A
    perfect renderer that nothing calls is invisible."""
    from app.services.phase_analytics_service import build_phase_report
    from app.widgets.terminal.analytics_panel import AnalyticsPanel

    _write(data_dir / "learning" / "advisories.jsonl", [_advice()])
    report = build_phase_report(16)
    assert "error" not in report, report.get("error")
    panel = AnalyticsPanel()
    html = panel._render(16, report)
    assert "ML advisor" in html
    assert "NEVER ADVISED" in html


def test_panel_module_does_not_import_execution():
    """tests/test_execution_safety.py forbids app/ reaching execution/.
    This section reads data/ through learning/ precisely so it can."""
    import ast
    from pathlib import Path

    source = Path(analytics_panel.__file__).read_text(encoding="utf-8-sig")
    imported = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            imported.update(a.name for a in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            imported.add(node.module)
    assert not [n for n in imported if n.split(".")[0] == "execution"], (
        f"analytics_panel imports {sorted(imported)}"
    )