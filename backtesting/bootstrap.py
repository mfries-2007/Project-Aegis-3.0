"""Research-only bootstrap confidence intervals for trade outcomes.

Phase B of the research-validity plan (docs/UPGRADE_ROADMAP.md). A backtest
reports a point estimate of expectancy; this module resamples the observed
trade PnLs (with replacement, deterministic seed) and reports the
distribution of the mean — the honest answer to "is this edge
distinguishable from zero, or from fee drag?".

Advisory only: never changes execution, thresholds, or the model path.
"""

from __future__ import annotations

import random

# Below this many trades the percentile CI is a lie of small samples.
MIN_TRADES = 20

DEFAULT_ITERATIONS = 10_000


def _percentile(sorted_values, percentile):
    if not sorted_values:
        return None
    position = (len(sorted_values) - 1) * percentile / 100.0
    lower = int(position)
    upper = min(lower + 1, len(sorted_values) - 1)
    weight = position - lower
    return sorted_values[lower] + (sorted_values[upper] - sorted_values[lower]) * weight


def bootstrap_expectancy(
    trades,
    iterations=DEFAULT_ITERATIONS,
    seed=0,
    confidence=0.95,
):
    """Percentile CI for mean trade PnL via resampling with replacement.

    Returns a dict with sufficient flag, CI bounds, point estimate, and a
    bootstrap one-sided p-style statistic: the fraction of resampled means
    that are <= 0 (the probability the edge is fee-drag-or-worse).
    """
    pnls = [float(t.get("pnl") or 0.0) for t in trades or []]
    if not pnls:
        return {
            "sufficient": False,
            "trades": 0,
            "note": "no completed trades",
        }
    if int(iterations) <= 0:
        raise ValueError("iterations must be positive")

    n = len(pnls)
    point = sum(pnls) / n

    rng = random.Random(seed)
    means = []
    for _ in range(int(iterations)):
        total = 0.0
        for _ in range(n):
            total += pnls[rng.randrange(n)]
        means.append(total / n)
    means.sort()

    alpha = (1.0 - confidence) / 2.0
    lower = _percentile(means, 100.0 * alpha)
    upper = _percentile(means, 100.0 * (1.0 - alpha))
    p_leq_zero = sum(1 for m in means if m <= 0.0) / len(means)

    return {
        "sufficient": n >= MIN_TRADES,
        "trades": n,
        "iterations": int(iterations),
        "seed": seed,
        "confidence": confidence,
        "expectancy": point,
        "ci_lower": lower,
        "ci_upper": upper,
        "prob_expectancy_leq_zero": round(p_leq_zero, 4),
        "note": (
            None
            if n >= MIN_TRADES
            else f"only {n} trades (< {MIN_TRADES}); CI is unreliable at this size"
        ),
    }


def compare_to_baseline(strategy_trades, baseline_trades, seed=0):
    """P(strategy mean > baseline mean) via pooled resampling.

    Both trade lists resampled independently; the reported probability is
    the fraction of simulation pairs where the strategy mean exceeds the
    baseline mean. Small-sample honesty: sufficient requires MIN_TRADES on
    both sides.
    """
    strat = [float(t.get("pnl") or 0.0) for t in strategy_trades or []]
    base = [float(t.get("pnl") or 0.0) for t in baseline_trades or []]
    if not strat or not base:
        return {"sufficient": False, "note": "both sides need trades"}
    iterations = DEFAULT_ITERATIONS
    rng = random.Random(seed)
    wins = 0
    for _ in range(iterations):
        s_mean = sum(strat[rng.randrange(len(strat))] for _ in strat) / len(strat)
        b_mean = sum(base[rng.randrange(len(base))] for _ in base) / len(base)
        if s_mean > b_mean:
            wins += 1
    return {
        "sufficient": len(strat) >= MIN_TRADES and len(base) >= MIN_TRADES,
        "strategy_trades": len(strat),
        "baseline_trades": len(base),
        "prob_strategy_beats_baseline": round(wins / iterations, 4),
        "seed": seed,
    }
