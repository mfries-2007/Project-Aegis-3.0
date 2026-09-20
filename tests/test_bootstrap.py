"""Bootstrap CI: determinism, bounds, small-sample honesty, comparisons."""
from backtesting.bootstrap import (
    MIN_TRADES,
    bootstrap_expectancy,
    compare_to_baseline,
)


def _trades(pnls):
    return [{"pnl": p} for p in pnls]


def test_positive_edge_ci_excludes_zero():
    # 60 wins of +3 and 40 losses of -1: mean +1.4, clearly positive.
    pnls = [3.0] * 60 + [-1.0] * 40
    result = bootstrap_expectancy(_trades(pnls), iterations=2000, seed=1)
    assert result["sufficient"] is True
    assert result["ci_lower"] > 0.0
    assert result["prob_expectancy_leq_zero"] < 0.05


def test_fee_drag_ci_sits_below_zero():
    # Zero edge: every trade is exactly the fee.
    pnls = [-0.08] * 100
    result = bootstrap_expectancy(_trades(pnls), iterations=2000, seed=1)
    assert result["ci_upper"] <= 0.0
    assert result["prob_expectancy_leq_zero"] > 0.95


def test_point_estimate_is_the_arithmetic_mean():
    pnls = [2.0, -1.0, 3.0, -1.0, 1.0] * 10
    result = bootstrap_expectancy(_trades(pnls), iterations=1000, seed=5)
    assert abs(result["expectancy"] - 0.8) < 1e-12


def test_small_sample_flags_insufficient():
    result = bootstrap_expectancy(_trades([1.0, -0.5, 2.0]), iterations=500, seed=1)
    assert result["sufficient"] is False
    assert "unreliable" in result["note"]


def test_deterministic_per_seed():
    pnls = [1.0, -0.4, 0.3, -0.2, 1.5, -0.9, 0.8, -0.1] * 10
    a = bootstrap_expectancy(_trades(pnls), iterations=1500, seed=42)
    b = bootstrap_expectancy(_trades(pnls), iterations=1500, seed=42)
    assert a["ci_lower"] == b["ci_lower"]
    assert a["ci_upper"] == b["ci_upper"]
    assert a["prob_expectancy_leq_zero"] == b["prob_expectancy_leq_zero"]


def test_ci_brackets_the_point_estimate():
    import random as _random

    rng = _random.Random(9)
    pnls = [rng.gauss(0.5, 2.0) for _ in range(200)]
    result = bootstrap_expectancy(_trades(pnls), iterations=3000, seed=11)
    assert result["ci_lower"] <= result["expectancy"] <= result["ci_upper"]


def test_compare_to_baseline_shape_and_insufficiency():
    strategy = _trades([1.0, -0.5] * 5)
    baseline = _trades([-0.08] * 4)
    result = compare_to_baseline(strategy, baseline, seed=3)
    assert result["sufficient"] is False
    assert 0.0 <= result["prob_strategy_beats_baseline"] <= 1.0


def test_compare_to_baseline_beats_fee_drag():
    strategy = _trades([1.2] * 30 + [-1.0] * 20)
    baseline = _trades([-0.08] * MIN_TRADES)
    result = compare_to_baseline(strategy, baseline, seed=3)
    assert result["sufficient"] is True
    assert result["prob_strategy_beats_baseline"] > 0.95


def test_empty_sides_are_insufficient():
    assert bootstrap_expectancy([])["sufficient"] is False
    result = compare_to_baseline(_trades([1.0]), [], seed=1)
    assert result["sufficient"] is False
