"""
Bayesian expectancy tracking — Beta posteriors per strategy|regime cell
(research-notes Tier B item; the upgrade from raw win-rate counts).

Raw win rates lie at 5-20 trades: 3W/1L reads 75%, a cold night 2W/7L
reads 22%, and the nightly memory acts on both point estimates. A
Beta(1, 1) prior — every win rate equally likely before evidence —
updated with a cell's closed trades yields a posterior whose MEAN is
naturally shrunk toward 0.5 in exact proportion to sample size, and
whose 90% credible interval states honestly how much we still don't
know. Small samples get wide intervals (low trust), large samples get
narrow ones (high trust) — no ad hoc minimum-trade thresholds.

Cell key: (strategy, regime) — the same grain the evidence table and
decay monitor already use, so consumers can join the three layers.

Outputs
    data/learning/bayesian_expectancy.json  nightly full-cell report
    build_cell_posterior(records)           (verdict dict, detail) per cell
    build_posteriors(records)               {cell_key: posterior}
    posterior_for_cell(posteriors, s, r)    exact / wildcard lookup helper
    credible_edge(posterior)                True when the lower bound
                                            proves a real edge

The report is a learning artifact: fail-open consumers (regime
evidence, confidence layers) treat a missing file as "no layer", never
an error. This module is read-only over the trade/learning stores.
"""

import json
import math
from pathlib import Path

from core.paths import DATA_DIR

REPORT_PATH = DATA_DIR / "learning" / "bayesian_expectancy.json"

# Beta(1, 1) = uniform prior: honest ignorance before any trades.
PRIOR_ALPHA = 1.0
PRIOR_BETA = 1.0

# 90% two-sided credible interval.
CREDIBLE_MASS = 0.90
_TAIL = (1.0 - CREDIBLE_MASS) / 2.0

# A cell needs this many closed trades before its lower bound can
# plausibly clear the edge floor; below it, credible_edge is trivially
# False (with a uniform prior the lower bound never exceeds 0.5 until
# wins dominate the sample).
MIN_CELL_TRADES = 3

# The edge bar: the posterior's LOWER bound must sit above this win
# rate for the cell's edge to be called credible (R-multiples around
# 1.5-2 make even 45% win rates profitable; 0.45 is deliberately
# conservative rather than optimistic).
EDGE_FLOOR = 0.45

_WIN_RESULTS = ("WIN",)


def _is_win(record) -> bool:
    result = str(record.get("result") or "").upper()
    if result in _WIN_RESULTS:
        return True
    pnl = record.get("pnl")
    if pnl is not None:
        try:
            return float(pnl) > 0
        except (TypeError, ValueError):
            return False
    return False


def _closed(records):
    for record in records:
        if record.get("pnl") is None:
            continue
        yield record


def _beta_pdf(x, a, b):
    """log pdf of Beta(a, b) at x, for grid evaluation."""
    if x <= 0.0 or x >= 1.0:
        return -math.inf
    return (a - 1.0) * math.log(x) + (b - 1.0) * math.log(1.0 - x)


def beta_credible_interval(alpha, beta, mass=CREDIBLE_MASS, grid=2001):
    """
    Equal-tailed credible interval of Beta(alpha, beta) via grid
    inversion of the normalized pdf. Pure python: no scipy dependency
    on this laptop, and grid=2001 bounds the error well under a
    percentage point of win rate — far below what trade counts justify.
    Returns (low, high).
    """
    if alpha <= 0 or beta <= 0:
        return 0.0, 1.0

    tail = (1.0 - mass) / 2.0
    xs = [i / (grid - 1) for i in range(1, grid - 1)]
    log_vals = [_beta_pdf(x, alpha, beta) for x in xs]
    peak = max(log_vals)
    weights = [math.exp(v - peak) for v in log_vals]
    total = sum(weights)
    if total <= 0:
        return 0.0, 1.0
    weights = [w / total for w in weights]

    low_tail = tail
    high_tail = tail
    low = 0.0
    high = 1.0
    acc = 0.0
    for x, w in zip(xs, weights):
        acc += w
        if acc >= low_tail:
            low = x
            break
    acc = 0.0
    for x, w in zip(reversed(xs), reversed(weights)):
        acc += w
        if acc >= high_tail:
            high = x
            break
    return round(low, 4), round(high, 4)


def build_cell_posterior(records):
    """
    Posterior verdict for one cell's records (order-independent).

    Returns (verdict_str, detail_dict). Never raises — malformed
    records count as neither wins nor losses.
    """
    wins = 0
    total = 0
    expectancy_r = []
    for record in _closed(records):
        total += 1
        if _is_win(record):
            wins += 1
        r = record.get("r_multiple")
        if r is not None:
            try:
                expectancy_r.append(float(r))
            except (TypeError, ValueError):
                pass

    if total < MIN_CELL_TRADES:
        return "LOW SAMPLE", {
            "trades": total,
            "wins": wins,
            "reason": f"fewer than {MIN_CELL_TRADES} closed trades",
        }

    alpha = PRIOR_ALPHA + wins
    beta = PRIOR_BETA + (total - wins)
    mean = alpha / (alpha + beta)
    low, high = beta_credible_interval(alpha, beta)

    mean_r = (
        sum(expectancy_r) / len(expectancy_r) if expectancy_r else None
    )
    detail = {
        "trades": total,
        "wins": wins,
        "win_rate_raw": round(wins / total, 4),
        "posterior_mean": round(mean, 4),
        "shrinkage": round(abs(mean - wins / total), 4),
        "credible_low": low,
        "credible_high": high,
        "credible_edge": bool(low > EDGE_FLOOR),
        "mean_r": round(mean_r, 4) if mean_r is not None else None,
        "alpha": round(alpha, 2),
        "beta": round(beta, 2),
    }
    if low > EDGE_FLOOR:
        return "CREDIBLE EDGE", detail
    if high < EDGE_FLOOR:
        return "NO EDGE (credible)", detail
    return "UNCERTAIN", detail


def _cell_key(record):
    strategy = record.get("strategy") or "unknown"
    regime = record.get("regime") or "unknown"
    return f"{strategy}|{regime}"


def build_posteriors(records):
    """
    Posterior verdicts for every strategy|regime cell in the learning
    store. Returns {cell_key: verdict_dict} where verdict_dict carries
    the verdict plus its detail fields flat.
    """
    cells = {}
    for record in _closed(records):
        cells.setdefault(_cell_key(record), []).append(record)

    posteriors = {}
    for key, cell_records in sorted(cells.items()):
        verdict, detail = build_cell_posterior(cell_records)
        entry = {"verdict": verdict}
        entry.update(detail)
        posteriors[key] = entry
    return posteriors


def posterior_for_cell(posteriors, strategy, regime):
    """
    Lookup with the evidence table's fallback ladder: exact
    strategy|regime first, then strategy|unknown, then None.
    Consumers decide their own confidence treatment of LOW SAMPLE.
    """
    if not posteriors:
        return None
    exact = posteriors.get(f"{strategy}|{regime}")
    if exact is not None:
        return exact
    return posteriors.get(f"{strategy}|unknown")


def save_report(posteriors, destination: Path = None):
    """Write the nightly report; returns the path written."""
    path = Path(destination) if destination else REPORT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "prior": {"alpha": PRIOR_ALPHA, "beta": PRIOR_BETA},
        "credible_mass": CREDIBLE_MASS,
        "edge_floor": EDGE_FLOOR,
        "cells": posteriors,
    }
    path.write_text(
        json.dumps(payload, sort_keys=True, indent=2), encoding="utf-8"
    )
    return path
