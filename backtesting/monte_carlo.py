"""Research-only Monte Carlo analysis of completed trade outcomes."""

from __future__ import annotations

import random
from statistics import mean


def _path_metrics(pnls):
    equity = 0.0
    peak = 0.0
    drawdown = 0.0
    losing_streak = 0
    longest_losing_streak = 0
    for pnl in pnls:
        equity += pnl
        peak = max(peak, equity)
        drawdown = max(drawdown, peak - equity)
        if pnl < 0:
            losing_streak += 1
            longest_losing_streak = max(longest_losing_streak, losing_streak)
        else:
            losing_streak = 0
    return {
        "ending_pnl": equity,
        "max_drawdown": drawdown,
        "longest_losing_streak": longest_losing_streak,
    }


def _percentile(values, percentile):
    if not values:
        return None
    ordered = sorted(values)
    position = (len(ordered) - 1) * percentile / 100
    lower = int(position)
    upper = min(lower + 1, len(ordered) - 1)
    weight = position - lower
    return ordered[lower] + (ordered[upper] - ordered[lower]) * weight


def run_monte_carlo(
    trades,
    simulations=10_000,
    seed=0,
    ruin_threshold=0.0,
):
    """Shuffle observed PnLs and report path-risk distributions.

    This intentionally does not invent new returns. It answers only how the
    observed outcomes behave under alternate trade ordering. A fixed seed
    makes reports reproducible; the result is advisory and never changes
    execution or strategy thresholds.
    """
    pnls = [float(trade.get("pnl") or 0.0) for trade in trades]
    if not pnls:
        return {
            "sufficient": False,
            "trades": 0,
            "simulations": 0,
            "note": "no completed trades",
        }
    if simulations <= 0:
        raise ValueError("simulations must be positive")

    rng = random.Random(seed)
    paths = []
    for _ in range(int(simulations)):
        shuffled = list(pnls)
        rng.shuffle(shuffled)
        paths.append(_path_metrics(shuffled))

    ending = [path["ending_pnl"] for path in paths]
    drawdowns = [path["max_drawdown"] for path in paths]
    streaks = [path["longest_losing_streak"] for path in paths]
    return {
        "sufficient": len(pnls) >= 10,
        "trades": len(pnls),
        "simulations": len(paths),
        "seed": seed,
        "observed": _path_metrics(pnls),
        "ending_pnl": {
            "p05": _percentile(ending, 5),
            "p50": _percentile(ending, 50),
            "p95": _percentile(ending, 95),
            "probability_negative": sum(value < 0 for value in ending) / len(ending),
        },
        "max_drawdown": {
            "p05": _percentile(drawdowns, 5),
            "p50": _percentile(drawdowns, 50),
            "p95": _percentile(drawdowns, 95),
        },
        "losing_streak": {
            "p50": _percentile(streaks, 50),
            "p95": _percentile(streaks, 95),
        },
        "probability_ruin": (
            sum(value <= ruin_threshold for value in ending) / len(ending)
        ),
        "note": (
            "insufficient sample for stable inference"
            if len(pnls) < 10
            else "trade-order reshuffle only; no new outcomes invented"
        ),
    }
