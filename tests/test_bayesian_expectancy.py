"""Bayesian expectancy: Beta posterior math and fail-open behavior."""

import json

import pytest

from learning.bayesian_expectancy import (
    MIN_CELL_TRADES,
    beta_credible_interval,
    build_cell_posterior,
    build_posteriors,
    posterior_for_cell,
    save_report,
)


def test_uniform_prior_interval():
    # Beta(1, 1) is uniform: the 90% interval spans [0.05, 0.95].
    low, high = beta_credible_interval(1.0, 1.0)
    assert low == pytest.approx(0.05, abs=0.01)
    assert high == pytest.approx(0.95, abs=0.01)


def test_degenerate_to_extreme():
    # 100 wins, 0 losses: lower bound must be far above a coin flip.
    low, high = beta_credible_interval(101.0, 1.0)
    assert low > 0.96
    assert high == pytest.approx(1.0, abs=0.01)


def test_interval_narrows_with_evidence():
    low5, high5 = beta_credible_interval(1 + 3, 1 + 2)  # 5 trades, 60%
    low50, high50 = beta_credible_interval(1 + 30, 1 + 20)  # 50 trades
    width5 = high5 - low5
    width50 = high50 - low50
    assert width50 < width5 / 2, "more data must tighten the interval"


def test_posterior_mean_shrinks_toward_half():
    # 3W/0L raw 100% — the posterior mean must sit well below it.
    verdict, detail = build_cell_posterior(
        [{"pnl": 10, "result": "WIN"} for _ in range(3)]
    )
    assert detail["posterior_mean"] < 0.85
    assert detail["win_rate_raw"] == 1.0


def test_few_wins_is_not_credible_edge():
    # 60% raw over 10 trades cannot prove an edge above the floor.
    records = [{"pnl": 10, "result": "WIN"} for _ in range(6)] + [
        {"pnl": -5, "result": "LOSS"} for _ in range(4)
    ]
    verdict, detail = build_cell_posterior(records)
    assert verdict != "CREDIBLE EDGE"
    assert not detail["credible_edge"]


def test_dominant_wins_is_credible_edge():
    records = [{"pnl": 10, "result": "WIN"} for _ in range(95)] + [
        {"pnl": -5, "result": "LOSS"} for _ in range(5)
    ]
    verdict, detail = build_cell_posterior(records)
    assert verdict == "CREDIBLE EDGE"
    assert detail["credible_edge"] is True
    assert detail["credible_low"] > 0.89
    assert detail["credible_low"] < detail["posterior_mean"] < detail["credible_high"]


def test_no_edge_is_credibly_below_floor():
    records = [{"pnl": 10, "result": "WIN"} for _ in range(10)] + [
        {"pnl": -5, "result": "LOSS"} for _ in range(90)
    ]
    verdict, detail = build_cell_posterior(records)
    assert verdict == "NO EDGE (credible)"
    assert detail["credible_high"] < 0.45


def test_low_sample_cells_fail_open():
    verdict, detail = build_cell_posterior(
        [{"pnl": 10, "result": "WIN"} for _ in range(MIN_CELL_TRADES - 1)]
    )
    assert verdict == "LOW SAMPLE"
    assert "credible_edge" not in detail


def test_open_and_malformed_records_are_ignored():
    records = (
        [{"pnl": None, "result": None}]  # open trade: not closed
        + [{"pnl": 1, "result": "WIN"} for _ in range(4)]
    )
    verdict, detail = build_cell_posterior(records)
    assert detail["trades"] == 4  # only closed rows counted


def test_build_posteriors_groups_by_cell():
    records = [
        {"strategy": "A", "regime": "R1", "pnl": 5, "result": "WIN"},
        {"strategy": "A", "regime": "R1", "pnl": 5, "result": "WIN"},
        {"strategy": "A", "regime": "R1", "pnl": -1, "result": "LOSS"},
        {"strategy": "B", "regime": None, "pnl": 5, "result": "WIN"},
        {"strategy": None, "regime": "R2", "pnl": 5, "result": "WIN"},
    ]
    posteriors = build_posteriors(records)
    assert set(posteriors) == {"A|R1", "B|unknown", "unknown|R2"}
    assert posteriors["A|R1"]["trades"] == 3


def test_lookup_ladder_exact_then_unknown():
    posteriors = {
        "A|R1": {"verdict": "CREDIBLE EDGE"},
        "A|unknown": {"verdict": "UNCERTAIN"},
    }
    assert posterior_for_cell(posteriors, "A", "R1") == {
        "verdict": "CREDIBLE EDGE"
    }
    assert posterior_for_cell(posteriors, "A", "R9") == {
        "verdict": "UNCERTAIN"
    }
    assert posterior_for_cell(posteriors, "Z", "R1") is None
    assert posterior_for_cell({}, "A", "R1") is None


def test_save_report_roundtrip(tmp_path):
    posteriors = {
        "A|R1": {
            "verdict": "CREDIBLE EDGE",
            "trades": 40,
            "credible_edge": True,
        }
    }
    path = save_report(posteriors, destination=tmp_path / "b.json")
    payload = json.loads(path.read_text(encoding="utf-8"))
    assert payload["cells"]["A|R1"]["credible_edge"] is True
    assert payload["prior"] == {"alpha": 1.0, "beta": 1.0}
