"""Deflated Sharpe: PSR math, trial-set deflation, honesty gates."""
import math
import random

from backtesting.deflated_sharpe import (
    deflated_sharpe,
    expected_max_sharpe,
    probabilistic_sharpe,
)


def _normal_trades(n, mean, sd, seed=7):
    rng = random.Random(seed)
    return [rng.gauss(mean, sd) for _ in range(n)]


def test_insufficient_sample_is_not_sufficient():
    result = probabilistic_sharpe(_normal_trades(10, 0.1, 1.0))
    assert result["sufficient"] is False
    assert "20" in result["note"]


def test_zero_variance_is_flagged():
    result = probabilistic_sharpe([5.0] * 40)
    assert result["sufficient"] is False
    assert "zero variance" in result["note"]


def test_strong_edge_has_high_psr_weak_edge_low():
    strong = probabilistic_sharpe(_normal_trades(120, 0.4, 1.0), benchmark=0.0)
    weak = probabilistic_sharpe(_normal_trades(120, 0.02, 1.0), benchmark=0.0)
    assert strong["sufficient"] and weak["sufficient"]
    assert strong["prob_true_sharpe_above_benchmark"] > 0.99
    assert weak["prob_true_sharpe_above_benchmark"] < 0.7


def test_negative_edge_psr_near_zero():
    result = probabilistic_sharpe(_normal_trades(120, -0.5, 1.0))
    assert result["prob_true_sharpe_above_benchmark"] < 0.05


def test_psr_against_higher_benchmark_falls():
    values = _normal_trades(120, 0.3, 1.0)
    low_bar = probabilistic_sharpe(values, benchmark=0.0)
    high_bar = probabilistic_sharpe(values, benchmark=0.25)
    assert high_bar["prob_true_sharpe_above_benchmark"] < (
        low_bar["prob_true_sharpe_above_benchmark"]
    )


def test_expected_max_sharpe_rises_with_trials():
    # Same dispersion, more trials -> higher expected max.
    few = expected_max_sharpe([0.5, -0.2, 0.1])
    many = expected_max_sharpe([0.5, -0.2, 0.1] * 10)
    assert few is not None and many is not None
    assert many > few


def test_expected_max_sharpe_needs_two_trials():
    assert expected_max_sharpe([0.5]) is None
    assert expected_max_sharpe([]) is None


def test_expected_max_sharpe_n_trials_override_prices_the_true_count():
    # Dispersion from 3 observed trials, deflation priced at 100:
    # SR0 must RISE with the wider trial set (more tries, better
    # lucky result expected).
    observed = expected_max_sharpe([0.1, 0.2, 0.3])
    true_count = expected_max_sharpe([0.1, 0.2, 0.3], n_trials=100)
    assert observed is not None and true_count is not None
    assert true_count > observed


def test_expected_max_sharpe_n_trials_never_deflates_below_observed():
    # A registry count smaller than the observed grid must clamp UP:
    # deflating at fewer trials than were seen would flatter SR0.
    observed = expected_max_sharpe([0.1, 0.2, 0.3])
    clamped = expected_max_sharpe([0.1, 0.2, 0.3], n_trials=1)
    assert clamped == observed


def test_deflated_sharpe_survives_only_real_edge():
    # One strong trial set: the best cell of a wide sweep.
    best_trades = _normal_trades(200, 0.35, 1.0, seed=11)
    trial_sharpes = [0.02, -0.05, 0.08, 0.0, 0.11, 0.15, 0.3]
    dsr = deflated_sharpe(best_trades, trial_sharpes)
    assert dsr["sufficient"]
    assert dsr["trials"] == 7
    assert dsr["prob_true_sharpe_above_sr0"] > 0.9


def test_deflated_sharpe_kills_marginal_edge():
    # Marginal edge that would pass PSR=0 but not after trying 50 configs.
    marginal = _normal_trades(60, 0.12, 1.0, seed=5)
    many_trials = [0.05 + 0.01 * i for i in range(50)]
    dsr = deflated_sharpe(marginal, many_trials)
    assert dsr["sufficient"]
    assert dsr["verdict"] == "EDGE NOT ESTABLISHED"


def test_deflated_sharpe_needs_trials():
    result = deflated_sharpe(_normal_trades(60, 0.2, 1.0), [0.1])
    assert result["sufficient"] is False
    assert "2 trial" in result["note"]
