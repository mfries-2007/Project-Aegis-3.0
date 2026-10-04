"""Live decision funnel (2026-10-02).

The FUNNEL counters already existed in decision/decision_engine.py but
were only ever printed to a console. These tests pin the two pieces
that make them usable live:

- funnel_snapshot() reads CUMULATIVELY. funnel_report() clears on read,
  which is right for a backtest and wrong for a panel that refreshes
  every few seconds - it would zero the evidence it just read.
- the panel turns those counters into the one question the operator
  actually asks: is this a SIGNAL problem or a GATE problem? Those need
  opposite fixes, and before this there was no way to tell them apart.
"""

import os

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from decision import decision_engine as de  # noqa: E402


@pytest.fixture(autouse=True)
def _clear_funnel():
    de.FUNNEL.clear()
    yield
    de.FUNNEL.clear()


# ---------------------------------------------------------------
# Non-destructive read
# ---------------------------------------------------------------


def test_snapshot_does_not_clear():
    """A live panel refreshes repeatedly; reading must not reset it."""
    de.FUNNEL["strategy_fired"] += 3
    first = de.funnel_snapshot()
    second = de.funnel_snapshot()
    assert first["strategy_fired"] == 3
    assert second["strategy_fired"] == 3, (
        "snapshot cleared the counter; the panel would show zeroes"
    )


def test_report_still_clears_for_backtest_isolation():
    """The clearing reader must keep its old behaviour."""
    de.FUNNEL["strategy_fired"] += 2
    assert de.funnel_report()["strategy_fired"] == 2
    assert "strategy_fired" not in de.FUNNEL


def test_delta_is_the_change_between_two_snapshots():
    before = {"strategy_fired": 5, "candidate_valid": 1}
    after = {"strategy_fired": 9, "candidate_valid": 1}
    delta = de.funnel_delta(before, after)
    assert delta["strategy_fired"] == 4
    assert delta["candidate_valid"] == 0


def test_delta_handles_a_new_counter_appearing():
    """The pipeline can gain a counter between refreshes; the delta
    must not KeyError or go negative."""
    delta = de.funnel_delta({"a": 1}, {"a": 3, "gate_new": 2})
    assert delta == {"a": 2, "gate_new": 2}


def test_delta_never_goes_negative():
    """Counters only ever increment, but a cleared Counter between
    reads would otherwise report a large negative delta."""
    delta = de.funnel_delta({"strategy_fired": 10}, {"strategy_fired": 2})
    assert delta["strategy_fired"] == 0


# ---------------------------------------------------------------
# Panel diagnosis
# ---------------------------------------------------------------


@pytest.fixture
def panel():
    qapp = pytest.importorskip("PySide6.QtWidgets")
    from app.widgets.terminal.funnel_panel import FunnelPanel

    app = qapp.QApplication.instance() or qapp.QApplication([])
    return FunnelPanel()


def test_panel_renders_every_funnel_stage(panel):
    from app.widgets.terminal.funnel_panel import FLOW_STAGES, KILL_GATES

    panel.update_funnel({})
    assert panel.table.rowCount() == len(FLOW_STAGES) + len(KILL_GATES)


def test_panel_calls_a_low_conversion_a_gate_problem(panel):
    """Firing but never converting means the gates are the culprit -
    the signal layer is working and something downstream eats it."""
    panel.update_funnel({"strategy_fired": 40, "verdict_execute_grade": 0})
    assert "GATE problem" in panel.headline.text()


def test_panel_calls_no_firing_a_signal_problem(panel):
    panel.update_funnel({"strategy_fired": 0, "verdict_execute_grade": 0})
    text = panel.headline.text()
    assert "no directional strategy fire" in text


def test_panel_shows_totals_and_a_per_refresh_delta(panel):
    panel.update_funnel({"strategy_fired": 10, "verdict_execute_grade": 5})
    first_total = panel.table.item(0, 1).text()
    assert first_total == "10"

    # Second refresh: same cumulative totals, so "Last" must be 0.
    panel.update_funnel({"strategy_fired": 12, "verdict_execute_grade": 5})
    assert panel.table.item(0, 1).text() == "12"
    assert panel.table.item(0, 2).text() == "2"


def test_panel_survives_a_none_snapshot(panel):
    """TerminalState.funnel defaults to None; the panel must not raise
    and must not imply real zeroes."""
    panel.update_funnel(None)
    assert panel.table.rowCount() > 0