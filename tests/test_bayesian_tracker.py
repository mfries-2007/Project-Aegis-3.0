"""Bayesian tracker + fractional Kelly (Thorp) tests."""

import pytest

from learning import bayesian_tracker as bt


def test_posterior_shrinks_small_samples():
    # 3/3 wins: raw 100%; Jeffreys posterior mean is 3.5/4 = 87.5%,
    # and the honest uncertainty lives in the credible band (the 95%
    # LOWER bound sits below 50% — a 3-trade sample proves nothing).
    post = bt.posterior(3, 0)
    assert post["sample"] == 3
    assert post["mean"] == pytest.approx(0.875, abs=1e-3)
    assert post["mean"] < post["raw_win_rate"]
    assert post["lower"] < 0.5
    assert post["shrinkage"] < 0


def test_posterior_converges_to_raw_with_sample():
    post = bt.posterior(60, 20)
    # Jeffreys prior: (60.5)/(60.5+20.5) — a hair below the raw 75%.
    assert post["mean"] == pytest.approx(60.5 / 81.0, abs=1e-3)
    assert abs(post["shrinkage"]) < 0.01
    # The credible band tightens with data.
    width_big = post["upper"] - post["lower"]
    small = bt.posterior(6, 2)
    width_small = small["upper"] - small["lower"]
    assert width_big < width_small


def test_beta_quantile_matches_reference_values():
    # Beta(2,2): exact CDF 3x^2 - 2x^3; scipy beta.ppf is the
    # reference. q95 solves 3x^2 - 2x^3 = 0.95 -> x = 0.86465.
    assert bt.beta_quantile(2, 2, 0.95) == pytest.approx(0.8646, abs=0.001)
    assert bt.beta_quantile(2, 2, 0.05) == pytest.approx(0.1354, abs=0.001)
    assert bt.beta_quantile(5, 5, 0.5) == pytest.approx(0.5, abs=1e-6)


def test_kelly_fraction_formula():
    # f* = p - (1-p)/b — the Thorp formula, uncapped.
    result = bt.kelly_fraction(0.6, 1.0, sample=100)
    assert result["kelly_raw"] == 0.2
    # Fractional quarter-Kelly, capped at 2%.
    assert result["fraction"] == 0.02  # 0.2 * 0.25 = 0.05 -> capped


def test_kelly_fraction_uncapped_path():
    import unittest.mock as mock

    with mock.patch.object(bt, "KELLY_MAX_FRACTION", 0.5):
        result = bt.kelly_fraction(0.6, 1.0, sample=100)
        assert result["fraction"] == 0.05  # 0.2 * 0.25, under the cap


def test_kelly_refuses_no_edge_and_thin_samples():
    # p at break-even for b=1 is 0.5 -> no edge.
    assert bt.kelly_fraction(0.5, 1.0, sample=100)["fraction"] == 0.0
    # Thin sample: refused even with a strong posterior.
    result = bt.kelly_fraction(0.8, 2.0, sample=3)
    assert result["fraction"] == 0.0
    assert "thin" in result["note"]
    # No payoff ratio: refused.
    assert bt.kelly_fraction(0.8, 0.0, sample=100)["fraction"] == 0.0


def test_group_recommendations_shape():
    records = []
    for index in range(20):
        records.append(
            {
                "strategy": "Trend Following",
                "regime": "TRENDING_BULL",
                "pnl": 10.0 if index % 2 == 0 else -5.0,
            }
        )
    recs = bt.group_recommendations(records)
    group = recs["Trend Following|TRENDING_BULL"]
    assert group["posterior"]["sample"] == 20
    assert group["posterior"]["raw_win_rate"] == 0.5
    assert group["payoff_ratio"] == 2.0
    assert group["kelly"]["fraction"] >= 0.0


def test_recommendations_roundtrip(tmp_path):
    records = [{"strategy": "S", "regime": "R", "pnl": 1.0}] * 15
    recs = bt.group_recommendations(records)
    path = bt.save_recommendations(recs, tmp_path / "bayes.json")
    assert path.exists()
    assert bt.load_recommendations(path) == recs