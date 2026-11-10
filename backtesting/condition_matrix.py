"""Per-condition evidence, attached to a run export.

WHY THIS EXISTS
---------------
The roadmap's per-cell pass bar (§4.2) is written in *conditions*, not
in aggregates: n >= 100 out-of-sample trades AND n >= 30 in each Tier A
condition that is not UNTESTED, no landmine bucket, and a bootstrap
lower bound above zero. Every one of those numbers is per condition, so
a run that only exports one expectancy cannot answer the bar — a cell
that makes money in TRENDING_BULL and bleeds in VOLATILE is not a
profitable cell, it is a filter pretending to be a strategy.

This module adds that slice to an existing export. It deliberately does
NOT run a backtest: the engine, the walk-forward, the cost model and the
bootstrap already exist, and a second engine would be a second set of
numbers to reconcile. It takes the trades the run already produced, the
candles it already decided on, and reports per condition.

THE LANDMINE RULE (§4.2 item 7), stated once, here, as code:

    any Tier A condition with n >= 20 trades and expectancy < -0.15R
    fails the cell.

That is the check that stops a cell being called tested when it has
only been tested in the market that happened to dominate the window.

Usage:

    from backtesting.condition_matrix import attach_condition_matrix
    attach_condition_matrix(export, trades, candles)
    export["condition_matrix"]["cells"]["VOLATILE"]["n"]  # may be 0

Acceptance is pinned by tests/test_condition_matrix.py, including a
deliberately bad fixture that must trip the landmine.
"""

from __future__ import annotations

from backtesting.bootstrap import bootstrap_expectancy

# The Tier A condition set, in the roadmap's own order. Kept as a
# constant rather than imported from tools.condition_coverage so the
# evidence layer does not depend on a CLI tool — but the NAMES are the
# labeller's, and tests/test_condition_matrix.py asserts they match, so
# the two cannot drift apart silently.
TIER_A = (
    "TRENDING_BULL",
    "TRENDING_BEAR",
    "RANGING_LOW_VOL",
    "RANGING_HIGH_VOL",
    "VOLATILE",
    "TRANSITION",
)

# §3.3: fewer than this many BARS of a condition in the development
# window marks it UNTESTED. The rule is about data, not trades — a cell
# can legitimately produce zero trades in a well-sampled condition, and
# that is a finding. A condition the corpus barely contains is not.
MIN_BARS_PER_CONDITION = 500

# §4.2 item 7. Both numbers are part of the rule; quoting one alone
# turns "no landmine" into "we did not look".
LANDMINE_MIN_TRADES = 20
LANDMINE_EXPECTANCY_FLOOR = -0.15

# §4.2 item 1: trades a non-UNTESTED condition needs before its own
# row can be trusted to gate a decision.
MIN_TRADES_PER_CONDITION = 30


def _label_by_entry(candles):
    """Timestamp -> condition, from the labeller's own vocabulary.

    Imported lazily so importing this module stays free of the tool's
    numpy/pandas import cost, which matters because the export path runs
    inside a backtest.
    """
    from tools.condition_coverage import label_bars, assign_conditions

    rows_in = list(candles or [])
    # The labeller computes ATR/ADX, so it needs OHLC. The export path
    # hands it whatever candles it was given and the manifest only reads
    # time/close (tests/test_experiment_registry.py passes one partial
    # candle), and attach_condition_matrix's own contract is that bars
    # which cannot be labelled produce an EMPTY label map -- every trade
    # unlabelled, every condition empty -- rather than an exception.
    # Raising here would abort the whole export, which is precisely the
    # outcome that hides the gap the matrix exists to expose.
    if rows_in and any(
        not isinstance(row, dict)
        or "high" not in row
        or "low" not in row
        or "close" not in row
        for row in rows_in
    ):
        return {}
    rows = assign_conditions(label_bars(rows_in))
    return {
        int(r["time"]): r["condition"]
        for r in rows
        if r.get("time") and r.get("condition")
    }


def _r_values(trades):
    """Per-trade R, preferring the trade's own R and falling back to
    stop-sized arithmetic rather than reporting R for only half a book.
    """
    out = []
    for trade in trades:
        value = trade.get("r_multiple")
        if value is None:
            risk = float(trade.get("risk_amount") or 0.0)
            pnl = trade.get("pnl")
            if not risk or pnl is None:
                continue
            value = float(pnl) / risk
        try:
            value = float(value)
        except (TypeError, ValueError):
            continue
        out.append(value)
    return out


def _cell(trades):
    """One condition's numbers: counts, win rate, PF, R expectancy, CI."""
    pnls = [float(t.get("pnl") or 0.0) for t in trades]
    r_values = _r_values(trades)
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]

    gross_win = sum(wins)
    gross_loss = -sum(losses)
    profit_factor = (
        round(gross_win / gross_loss, 4) if gross_loss > 0 else None
    )

    expectancy_r = (
        round(sum(r_values) / len(r_values), 4) if r_values else None
    )
    # The bootstrap is run over R, not dollars: the bar is written in R
    # and a dollar CI would change meaning with the sizing policy.
    r_trades = [{"pnl": r} for r in r_values]
    ci = bootstrap_expectancy(r_trades) if r_trades else {}

    return {
        "n": len(trades),
        "n_r_scored": len(r_values),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": (
            round(len(wins) / len(trades), 4) if trades else None
        ),
        "profit_factor": profit_factor,
        "expectancy_r": expectancy_r,
        "total_pnl": round(sum(pnls), 6) if pnls else None,
        # Key names are bootstrap_expectancy's own (ci_lower / ci_upper /
        # prob_expectancy_leq_zero). Reading "lower" here would return
        # None on every cell and make every interval look absent.
        "expectancy_ci_lower": ci.get("ci_lower"),
        "expectancy_ci_upper": ci.get("ci_upper"),
        "p_expectancy_leq_zero": ci.get("prob_expectancy_leq_zero"),
        "ci_sufficient": ci.get("sufficient", False),
    }


def build_condition_matrix(trades, candles):
    """Per-condition slice of one run's trades.

    Every Tier A condition appears, including the empty ones. A missing
    row is a failed report (§3.3), and the zeros are the interesting
    part: they are how "we never tested this" becomes visible.
    """
    by_time = _label_by_entry(candles)
    buckets = {name: [] for name in TIER_A}
    unlabelled = []

    for trade in trades:
        opened = trade.get("opened_at") or trade.get("entry_time")
        condition = by_time.get(int(opened)) if opened else None
        if condition is None:
            unlabelled.append(trade)
            continue
        buckets.setdefault(condition, []).append(trade)

    cells = {}
    landmines = []
    for name in TIER_A:
        cell = _cell(buckets.get(name, []))
        cell["labelled"] = True
        if cell["n"] >= LANDMINE_MIN_TRADES and (
            cell["expectancy_r"] is not None
            and cell["expectancy_r"] < LANDMINE_EXPECTANCY_FLOOR
        ):
            landmines.append(
                {
                    "condition": name,
                    "n": cell["n"],
                    "expectancy_r": cell["expectancy_r"],
                    "floor": LANDMINE_EXPECTANCY_FLOOR,
                }
            )
        cells[name] = cell

    return {
        "cells": cells,
        "unlabelled_trades": len(unlabelled),
        "trades_total": len(trades),
        "labelled_total": len(trades) - len(unlabelled),
        "landmine": {
            "failed": bool(landmines),
            "breaches": landmines,
            "min_trades": LANDMINE_MIN_TRADES,
            "expectancy_floor": LANDMINE_EXPECTANCY_FLOOR,
        },
    }


def bar_counts(candles):
    """How much of each condition the corpus actually contains.

    Kept separate from the trade slice because UNTESTED is a statement
    about DATA (§3.3), not about how many trades happened to fire.
    """
    by_time = _label_by_entry(candles)
    counts = {name: 0 for name in TIER_A}
    for condition in by_time.values():
        if condition in counts:
            counts[condition] += 1
    tested = [
        name for name, n in counts.items() if n >= MIN_BARS_PER_CONDITION
    ]
    return {
        "bars": counts,
        "min_bars": MIN_BARS_PER_CONDITION,
        "untested": [name for name in TIER_A if name not in tested],
        "tested": tested,
    }


def attach_condition_matrix(export, trades, candles):
    """Add the condition slice to a run export, in place. Returns it.

    Fail-closed in the direction that matters: a run whose bars cannot
    be labelled still gets a matrix, but with every trade counted as
    unlabelled and every condition empty, so the report cannot look
    complete when the labelling failed.
    """
    matrix = build_condition_matrix(trades, candles)
    coverage = bar_counts(candles) if candles else {
        "bars": {name: 0 for name in TIER_A},
        "min_bars": MIN_BARS_PER_CONDITION,
        "untested": list(TIER_A),
        "tested": [],
    }
    matrix["coverage"] = coverage
    matrix["untested_conditions"] = coverage["untested"]
    export["condition_matrix"] = matrix
    return export


__all__ = [
    "LANDMINE_EXPECTANCY_FLOOR",
    "LANDMINE_MIN_TRADES",
    "MIN_BARS_PER_CONDITION",
    "MIN_TRADES_PER_CONDITION",
    "TIER_A",
    "attach_condition_matrix",
    "bar_counts",
    "build_condition_matrix",
]
