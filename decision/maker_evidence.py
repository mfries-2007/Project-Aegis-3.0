"""Maker-trial evidence: one owner for the fill-rate/adverse-selection math.

tools/maker_trial_report.py (text report) and the terminal's maker panel
(app/widgets/terminal/maker_panel.py) both need the same dependent
variables of docs/MAKER_ENTRY_EXPERIMENT.md — fill rate per strategy,
adverse selection per fill in ATR units — computed from the trial's
event file. This module holds that aggregation once; the report prints
it, the panel renders it.

All functions are torn-line safe: a writer killed mid-append loses one
row, never the aggregation. Fail-open: a missing event file yields an
empty result, never an exception.
"""

from __future__ import annotations

import json
from collections import defaultdict

from core.paths import DATA_DIR

MAKER_EVENTS_PATH = DATA_DIR / "execution" / "maker_events.jsonl"

TERMINAL = {
    "REST_FILLED": "filled",
    "REST_CANCELLED_TIMEOUT": "timeout",
    "REST_CANCELLED_CROSSED": "crossed",
}


def load_events(path=MAKER_EVENTS_PATH):
    """Event rows from the trial's append-only file; torn lines skipped."""
    rows = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        return []
    return rows


def count_outcomes(events, key=None):
    """Rest outcomes per cell, keyed by `key` (default: strategy).

    Pass `key=lambda row: (strategy, side)` for the report's per-side
    cells; the panel's pooled per-strategy cells are the default.
    """
    if key is None:
        key = _cell_key
    cells = defaultdict(
        lambda: {
            "placed": 0, "filled": 0, "timeout": 0, "crossed": 0,
        }
    )
    for row in events:
        if row.get("event") != "REST_PLACED":
            continue
        cells[key(row)]["placed"] += 1
    for row in events:
        status = TERMINAL.get(row.get("event"))
        if status is None:
            continue
        cells[key(row)][status] += 1
    return dict(cells)


def fill_rate(events):
    """Rest outcomes per strategy cell (sides pooled)."""
    return count_outcomes(events)


def _cell_key(row):
    return str(row.get("strategy") or "unknown")


def _mean(values):
    return sum(values) / len(values) if values else None


def slippage_stats(events, key=None):
    """Realized slippage per fill: fill_price vs intended_entry_price.

    Positive = paid more than intended (BUY) / received less (SELL) —
    the cost of the retrace never being exact. None when no fill in
    the cell carries both prices (older events predate the field).
    """
    if key is None:
        key = _cell_key
    cells = defaultdict(list)
    for row in events:
        if row.get("event") != "REST_FILLED":
            continue
        intended = row.get("intended_entry_price")
        filled = row.get("fill_price")
        if intended is None or filled is None:
            # fall back to the limit-vs-fill pair the Stage 1 service
            # records (fill_price + limit_price)
            intended = row.get("limit_price")
        if intended is None or filled is None:
            continue
        try:
            cells[key(row)].append(float(filled) - float(intended))
        except (TypeError, ValueError):
            continue
    return {
        cell: {
            "fills": len(values),
            "mean_slippage": round(_mean(values), 6),
            "worst_slippage": round(max(values, key=abs), 6),
        }
        for cell, values in cells.items()
    }


def rest_seconds_stats(events, key=None):
    """Wall-clock rest durations per cell (fills and terminal cancels).

    Both stages now record rest_seconds; the fill-rate denominators
    and the timeout comparison (Stage 0 vs Stage 1) normalize on this
    instead of incomparable bar/tick counts.
    """
    if key is None:
        key = _cell_key
    cells = defaultdict(list)
    for row in events:
        if row.get("event") not in TERMINAL:
            continue
        value = row.get("rest_seconds")
        if value is None:
            continue
        try:
            cells[key(row)].append(float(value))
        except (TypeError, ValueError):
            continue
    return {
        cell: {
            "rests": len(values),
            "mean_rest_seconds": round(_mean(values), 1),
            "max_rest_seconds": round(max(values), 1),
        }
        for cell, values in cells.items()
    }


def summarize(events):
    """Panel-ready rows: one per strategy with the gate verdict.

    Row shape: {strategy, placed, filled, timeout, crossed,
    fill_rate_pct, mean_slippage, mean_rest_seconds, verdict} where
    verdict applies the pre-registered fill-rate gate (>= 50% to
    continue, < 50% once >= 10 rests).
    """
    slip = slippage_stats(events)
    rests = rest_seconds_stats(events)
    rows = []
    for strategy, cell in sorted(fill_rate(events).items()):
        placed = cell["placed"]
        rate = 100.0 * cell["filled"] / placed if placed else None
        if placed < 10:
            verdict = "COLLECTING"
        elif rate is not None and rate >= 50.0:
            verdict = "PASS"
        else:
            verdict = "FAIL"
        rows.append(
            {
                "strategy": strategy,
                "placed": placed,
                "filled": cell["filled"],
                "timeout": cell["timeout"],
                "crossed": cell["crossed"],
                "fill_rate_pct": round(rate, 1) if rate is not None else None,
                "mean_slippage": (slip.get(strategy) or {}).get(
                    "mean_slippage"
                ),
                "mean_rest_seconds": (rests.get(strategy) or {}).get(
                    "mean_rest_seconds"
                ),
                "verdict": verdict,
            }
        )
    return rows
