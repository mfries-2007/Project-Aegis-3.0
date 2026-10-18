"""Tests for the accrual-target tools.

Two lessons from this repo shape what these pin:

  * `docs/XRP_DOGE_FUNDING_LOG.md` §5 — "never pin the SIGN of a
    regenerated export". So nothing here asserts a measured value (a
    round re-run moves those). The tests pin STRUCTURE, PURE MATH and
    the operator's fixed thresholds, all of which are policy rather
    than data.
  * `backtesting/geometry_sweep.py` — a grid point where most trades
    never resolve ranks first by being marked at a favourable price.
    The unresolvable case is asserted explicitly so that gate cannot
    quietly stop applying.
"""

from __future__ import annotations

import json
import subprocess
import sys

import pytest

from tools import accrual_dashboard as dash
from tools import target_geometry_sweep as sweep


# ----------------------------------------------------------- the dashboard

def test_the_target_is_exactly_the_operator_bar():
    """The thresholds are policy. If they drift, the tool lies."""
    assert dash.TARGET_ROWS_PER_WEEK == 100.0
    assert dash.TARGET_WIN_RATE == 70.0
    assert dash.TARGET_FEE_SHARE == 10.0
    assert dash.TARGET_MIN_TRADES == 30
    assert dash.TARGET_P_LEQ_ZERO == 0.20


def test_dashboard_shape_is_stable():
    """Every consumer keys off these names; a missing one is a crash."""
    report = dash.build_dashboard()
    for key in ("target", "rows", "cells", "qualifying_cells", "funnel"):
        assert key in report, f"dashboard is missing {key!r}"
    for key in (
        "total", "last_7d", "per_week_7d", "per_week_14d",
        "per_day_needed",
    ):
        assert key in report["rows"], f"rows is missing {key!r}"
    assert report["rows"]["total"] >= report["rows"]["last_7d"] >= 0
    assert report["rows"]["per_day_needed"] == pytest.approx(100 / 7, 0.1)


def test_rates_are_never_negative_and_the_gap_is_honest():
    rows = dash.build_dashboard()["rows"]
    assert rows["per_week_7d"] >= 0
    assert rows["per_week_14d"] >= 0
    gap = rows["gap_multiplier"]
    if gap is None:
        assert rows["per_week_7d"] == 0
    else:
        assert gap >= 1.0 or rows["per_week_7d"] >= 100.0


def test_verdict_reports_every_missing_bar():
    """A cell failing all three must name all three, not just the first."""
    cell = {"n": 5, "win_rate": 20.0, "fee_share": 50.0, "prob_leq_zero": 0.9}
    misses = dash._cell_verdict(cell)
    assert any("n=5" in m for m in misses)
    assert any(m.startswith("WR=") for m in misses)
    assert any(m.startswith("fee=") for m in misses)
    assert any(m.startswith("P(exp<=0)=") for m in misses)


def test_a_clean_cell_reports_no_misses():
    cell = {"n": 41, "win_rate": 76.5, "fee_share": 3.4, "prob_leq_zero": 0.05}
    assert dash._cell_verdict(cell) == []


def test_unknown_fee_is_named_not_scored_as_zero():
    """Zero share would read as 'solved the fee problem'."""
    cell = {"n": 41, "win_rate": 76.5, "fee_share": None, "prob_leq_zero": 0.05}
    assert "fee share unknown" in dash._cell_verdict(cell)


def test_missing_p_value_does_not_invent_a_failure():
    cell = {"n": 41, "win_rate": 76.5, "fee_share": 3.4, "prob_leq_zero": None}
    assert dash._cell_verdict(cell) == []


def test_cli_json_is_parseable():
    out = subprocess.run(
        [sys.executable, "-m", "tools.accrual_dashboard", "--json"],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
        check=False,
    )
    assert out.returncode == 0, out.stderr
    payload = json.loads(out.stdout)
    assert payload["target"]["rows_per_week"] == 100.0
    assert isinstance(payload["cells"], list)


# --------------------------------------------------------- the sweep tool

def test_fee_share_conversion_matches_the_definition():
    """fee share = toll R / captured R, captured = WR * target R."""
    # 0.04R of toll against 0.7 * 0.5 = 0.35R captured -> 11.43%
    assert sweep.fee_share_percent(0.04, 0.7, 0.5) == pytest.approx(11.43, 0.01)
    # A 10% share is exactly one tenth of the capture.
    assert sweep.fee_share_percent(0.035, 0.7, 0.5) == pytest.approx(10.0)


def test_fee_share_is_none_when_nothing_is_captured():
    """A cell with no wins did not solve the fee problem."""
    assert sweep.fee_share_percent(0.04, 0.0, 0.5) is None


def test_a_point_must_clear_every_bar_to_count():
    point = {
        "comparable": True,
        "resolved_fraction": 1.0,
        "win_rate": 0.765,
        "fee_toll_r": 0.025,   # 0.025 / (0.765*0.6) = 5.4% -> passes
        "tp_r": 0.6,
        "resolved_net_avg_r": 0.1487,
    }
    assert sweep.classify(point) == []


def test_each_bar_is_reported_when_it_fails():
    base = {
        "comparable": True,
        "resolved_fraction": 1.0,
        "win_rate": 0.90,
        "fee_toll_r": 0.001,
        "tp_r": 0.5,
        "resolved_net_avg_r": 0.5,
    }
    # Win rate below the bar.
    misses = sweep.classify(dict(base, win_rate=0.50))
    assert any("WR=" in m for m in misses)
    # Fee share above the bar: 0.20 / (0.9*0.5) = 44%.
    misses = sweep.classify(dict(base, fee_toll_r=0.20))
    assert any("fee=" in m for m in misses)
    # Non-positive expectancy.
    misses = sweep.classify(dict(base, resolved_net_avg_r=-0.01))
    assert any("expectancy" in m for m in misses)
    # Mostly unresolved: the fake-optimum gate (measured 2026-10-02).
    misses = sweep.classify(dict(base, resolved_fraction=0.64, comparable=False))
    assert any("resolved" in m for m in misses)


def test_the_grid_is_pre_registered_and_covers_high_win_rate_shapes():
    """The grid is fixed before the data is read — no fitted points.

    Sub-1R targets are mandatory: a 70% win rate is unreachable above
    1R without an implausible edge, so a grid of only 1R+ targets would
    guarantee the answer 'impossible' before any data was loaded.
    """
    assert isinstance(sweep.STOPS, tuple)
    assert isinstance(sweep.TARGETS_R, tuple)
    assert len(sweep.GRID) == len(sweep.STOPS) * len(sweep.TARGETS_R)
    assert min(sweep.TARGETS_R) < 1.0, "grid must reach sub-1R targets"
    assert max(sweep.STOPS) >= 0.03, (
        "fee share under 10% at taker needs a captured move above 1.18% "
        "of price, which a sub-3% stop cannot carry"
    )


def test_the_cell_loader_names_what_is_missing():
    with pytest.raises(SystemExit):
        sweep.load_cell("NOPEUSD_NOSUCHMODE")


def test_a_sweep_over_the_real_export_returns_the_documented_shape():
    """Read-only over whatever export the round last wrote.

    Deliberately asserts SHAPE only: the values move every round, and a
    test that pinned them would rot the moment a launcher re-ran
    (the DOGE SWING sign flip of 2026-10-11 is the precedent).
    """
    try:
        report = sweep.run("XRPUSD_SWING", policies=("taker",))
    except SystemExit as missing:
        pytest.skip(str(missing))
    for key in ("cell", "trades", "target", "grid_points", "policies", "hits"):
        assert key in report, f"sweep report is missing {key!r}"
    assert report["grid_points"] == len(sweep.GRID)
    assert isinstance(report["hits"], list)
    for hit in report["hits"]:
        assert hit["win_rate"] >= sweep.TARGET_WIN_RATE
        assert hit["fee_share"] < sweep.TARGET_FEE_SHARE
        assert hit["net_avg_r"] > 0
