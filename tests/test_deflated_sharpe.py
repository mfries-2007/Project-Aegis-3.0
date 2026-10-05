"""Deflated Sharpe: does the trial-count correction actually bite?

These are property tests, not regression pins on decimal output. The
arithmetic is checked against the closed-form expected maximum of N
normals (Bailey & Lopez de Prado 2014, eq. 8), which for N=10 is about
1.54 -- close enough to catch a sign error or a wrong inverse-normal
argument, without pretending the asymptotic form is exact at small N.

The properties that matter, and would fail if the correction were
removed or quietly neutered:

  * the expected maximum is ZERO for one trial and RISES with N, so
    searching harder raises the bar;
  * a Sharpe that clears the bar at N=1 FAILS at N>=10 -- the whole
    point, and the reason a selection-biased number must not ship;
  * DSR is monotone non-increasing in n_trials;
  * an unmeasurable case is None with a reason, never 0.0. A DSR of
    0.0 is a damning measurement; None means the inputs were too thin
    to ask. Collapsing them is how a four-trade sample becomes
    evidence.
"""

from __future__ import annotations

import math
import random

import pytest

from learning.deflated_sharpe import (
    DSR_GATE,
    EULER_GAMMA,
    MIN_RETURNS,
    deflated_sharpe,
    expected_max_sharpe,
    from_returns,
    probabilistic_sharpe,
    sharpe_ratio,
)


def _series(seed=7, n=400, mu=0.01, sigma=0.03):
    rng = random.Random(seed)
    return [rng.gauss(mu, sigma) for _ in range(n)]


class TestExpectedMax:
    def test_one_trial_has_no_maximum_to_exceed(self):
        """At N=1 there is nothing to have been lucky about."""
        assert expected_max_sharpe(1) == 0.0

    def test_rises_with_trials(self):
        """Searching harder must raise the bar, monotonically."""
        values = [expected_max_sharpe(n) for n in range(1, 200)]
        assert all(a < b for a, b in zip(values, values[1:])), (
            "expected max Sharpe must strictly increase with n_trials"
        )

    def test_matches_the_closed_form_at_n10(self):
        """E[max of 10 standard normals] is ~1.54."""
        got = expected_max_sharpe(10)
        assert 1.4 < got < 1.7, got

    def test_two_trials_is_close_to_one_over_sqrt_pi(self):
        """Exact value for N=2 is 1/sqrt(pi) = 0.5642."""
        assert expected_max_sharpe(2) == pytest.approx(
            1.0 / math.sqrt(math.pi), abs=0.08
        )

    def test_unusable_trial_count_is_none_not_zero(self):
        assert expected_max_sharpe(0) is None
        assert expected_max_sharpe(-5) is None


class TestProbabilisticSharpe:
    def test_symmetric_series_reduces_to_the_t_statistic(self):
        """With skew=0 and Pearson kurtosis=3 the PSR is just Phi(z)."""
        n, sr = 100, 0.5
        got = probabilistic_sharpe(sr, n, skew=0.0, kurtosis=3.0, benchmark=0.0)
        # z = sr * sqrt(n-1) / sqrt(1 - g3*sr + ((g4-1)/4)*sr^2)
        denom = math.sqrt(1.0 + ((3.0 - 1.0) / 4.0) * sr * sr)
        z = sr * math.sqrt(n - 1) / denom
        assert got == pytest.approx(0.5 * (1.0 + math.erf(z / math.sqrt(2.0))))

    def test_too_few_observations_is_none(self):
        assert probabilistic_sharpe(1.0, 1) is None

    def test_degenerate_variance_is_none_not_a_number(self):
        """Variance goes negative only when skew cancels it out.

        The term is 1 - g3*SR + ((g4-1)/4)*SR^2, so a healthy-looking
        Sharpe with positive kurtosis is perfectly measurable; the
        failure needs skew large enough to overwhelm it.
        """
        # 1 - 2.0*1.0 + ((3-1)/4)*1.0 = -0.5
        assert probabilistic_sharpe(1.0, 100, skew=2.0, kurtosis=3.0) is None
        # and the well-behaved case genuinely computes
        assert probabilistic_sharpe(5.0, 100, skew=0.0, kurtosis=3.0) is not None


class TestTheCorrectionBites:
    """The property that justifies the whole module."""

    def test_a_sharpe_that_passes_alone_fails_after_a_search(self):
        returns = _series()
        alone = from_returns(returns, 1)
        searched = from_returns(returns, 10)
        assert alone["dsr"] >= DSR_GATE
        assert searched["dsr"] < DSR_GATE, (
            "a Sharpe earned from 10 trials must not clear the bar that a "
            "single trial clears; otherwise the correction is decorative"
        )

    def test_verdict_flips_with_trial_count(self):
        returns = _series()
        assert from_returns(returns, 1)["verdict"] == "deflated-ok"
        assert from_returns(returns, 50)["verdict"] == "deflated"

    def test_dsr_is_monotone_in_trials(self):
        returns = _series()
        values = [from_returns(returns, n)["dsr"] for n in (1, 5, 20, 100)]
        assert all(a >= b for a, b in zip(values, values[1:]))

    def test_a_very_strong_sharpe_still_survives_a_big_search(self):
        """Deflation must not be a blanket refusal to ship anything."""
        strong = _series(mu=0.06, sigma=0.02, n=600)
        out = from_returns(strong, 100)
        # E[max] at N=100 is ~2.53, so this has to clear that, not just
        # "a Sharpe above zero".
        assert out["sharpe"] > out["expected_max_sharpe"]
        assert out["verdict"] == "deflated-ok", out


class TestNotMeasurable:
    def test_thin_series_is_none_with_a_reason(self):
        out = from_returns([0.01, -0.02, 0.03], 10)
        assert out["dsr"] is None
        assert out["verdict"] is None
        assert out["reason"], "an unmeasurable result must say why"
        assert str(MIN_RETURNS) in out["reason"]

    def test_zero_variance_series_is_none_not_zero(self):
        """A flat series is unmeasurable, NOT a Sharpe of 0.

        Reporting 0.0 here would read as "the strategy is exactly
        break-even", which is a measurement. It is actually no data.
        """
        out = from_returns([0.01] * 50, 10)
        assert out["sharpe"] is None
        assert out["dsr"] is None
        assert out["verdict"] is None
        assert "unmeasurable" in out["reason"]

    def test_single_return_is_none(self):
        assert sharpe_ratio([0.01]) is None

    def test_empty_series_is_none(self):
        assert sharpe_ratio([]) is None

    def test_bad_trial_count_is_reported_not_crashed(self):
        out = deflated_sharpe(1.0, 100, 0)
        assert out["dsr"] is None
        assert out["reason"]


class TestConsistency:
    def test_from_returns_keeps_the_four_inputs_consistent(self):
        """Hand-rolled versions pass an annualised Sharpe with per-obs n.

        This asserts the convenience path cannot drift from the series it
        was given.
        """
        returns = _series(n=200)
        out = from_returns(returns, 20)
        manual = deflated_sharpe(
            sharpe_ratio(returns), len(returns), 20,
            skew=out["skew"], kurtosis=out["kurtosis"],
        )
        assert out["dsr"] == pytest.approx(manual["dsr"])

    def test_dsr_is_a_probability(self):
        for n in (1, 7, 60, 500):
            out = from_returns(_series(), n)
            assert 0.0 <= out["dsr"] <= 1.0

    def test_expected_max_is_reported_alongside(self):
        """Reporting only the DSR hides how far off the mark a strategy is."""
        out = from_returns(_series(), 25)
        assert out["expected_max_sharpe"] == pytest.approx(
            expected_max_sharpe(25)
        )
        assert out["sharpe"] is not None


class TestGateConstant:
    def test_gate_is_demanding(self):
        """A 0.90 bar would pass ~one lucky winner per ten searches."""
        assert DSR_GATE >= 0.95

    def test_euler_gamma_is_the_real_one(self):
        assert EULER_GAMMA == pytest.approx(0.5772156649, abs=1e-9)