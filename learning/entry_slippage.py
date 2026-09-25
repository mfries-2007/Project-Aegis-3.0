"""Measured entry-slippage distributions from the demo records.

The cost model's flat 0.02% slippage estimate
(backtesting/strategy_validator.py) is a guess; the demo recorder now
measures the real thing per close: intended_entry_price (registered at
rest/entry time, immutable) vs entry_fill_price (the exchange fill).
This module aggregates those measurements into per strategy x session
distributions so validation and the maker trial use what the market
actually charged, not what we assumed.

Sources, in preference order:
- data/trades/completed_trades.jsonl  (demo recorder closes: rich)
- data/aegis.db trades table          (SQLite lifecycle store)

Fail-open everywhere: an unreadable source yields fewer cells, never an
exception. Rows without both price fields (the pre-A5 records) are
skipped — that is why this layer reports its row counts.
"""

from __future__ import annotations

import json
import sqlite3
from collections import defaultdict

from core.paths import DATA_DIR

COMPLETED_TRADES_PATH = DATA_DIR / "trades" / "completed_trades.jsonl"
TRADES_DB_PATH = DATA_DIR / "aegis.db"


def _session_bucket(hour):
    """Same boundaries as learning.model_trainer.session_bucket."""
    if hour is None:
        return "UNKNOWN"
    if 0 <= hour < 8:
        return "ASIA"
    if 8 <= hour < 13:
        return "EU"
    return "US"


def _hour_of(row):
    """Entry hour from the timestamp fields the stores actually use."""
    for key in ("opened_at", "entry_time", "time", "closed_at", "timestamp"):
        value = row.get(key)
        if isinstance(value, str) and len(value) >= 13:
            try:
                return float(value[11:13])
            except (TypeError, ValueError):
                continue
    return None


def _slippage_bps_of(row):
    """Slippage in bps from the row's fields, or None when unmeasured."""
    value = row.get("entry_slippage_bps")
    if value is not None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    intended = row.get("intended_entry") or row.get("intended_entry_price")
    filled = row.get("entry_fill_price") or row.get("entry_price")
    try:
        intended = float(intended)
        filled = float(filled)
    except (TypeError, ValueError):
        return None
    if intended <= 0 or filled <= 0:
        return None
    # Positive slippage = paid more than intended: a BUY filling above
    # intent (fill - intended > 0) or a SELL filling below it (< 0).
    side = str(row.get("side") or "").upper()
    raw = (filled - intended) / intended
    return round(10000.0 * (raw if side == "BUY" else -raw), 2)


def collect_rows():
    """Measured rows from both stores, demo recorder closes first."""
    rows = []
    try:
        with open(COMPLETED_TRADES_PATH, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError:
        pass
    try:
        conn = sqlite3.connect(str(TRADES_DB_PATH))
        conn.row_factory = sqlite3.Row
        try:
            db_rows = conn.execute(
                "SELECT symbol, strategy, side, intended_entry,"
                " entry_fill_price, entry_slippage_bps, timestamp, regime"
                " FROM trades"
            ).fetchall()
            rows.extend(dict(r) for r in db_rows)
        finally:
            conn.close()
    except (sqlite3.Error, OSError):
        pass
    return rows


def slippage_distribution(rows=None):
    """Per strategy x session cell stats over measured rows.

    Row shape: {strategy, session, n, mean_bps, median_bps, p90_bps,
    worst_bps} — None stats when a cell has no measured rows. Positive
    bps = paid worse than intended; negative = improved on intent.
    """
    if rows is None:
        rows = collect_rows()
    buckets = defaultdict(list)
    measured = skipped = 0
    for row in rows:
        bps = _slippage_bps_of(row)
        if bps is None:
            skipped += 1
            continue
        measured += 1
        strategy = str(row.get("strategy") or "unknown")
        session = _session_bucket(_hour_of(row))
        buckets[(strategy, session)].append(bps)

    cells = {}
    for (strategy, session), values in sorted(buckets.items()):
        ordered = sorted(values)
        n = len(ordered)
        cells[f"{strategy}|{session}"] = {
            "strategy": strategy,
            "session": session,
            "n": n,
            "mean_bps": round(sum(ordered) / n, 2),
            "median_bps": ordered[n // 2],
            "p90_bps": ordered[min(n - 1, int(0.9 * n))],
            "worst_bps": ordered[-1],
        }
    return {
        "cells": cells,
        "measured_rows": measured,
        "skipped_rows": skipped,
    }


def default_slippage_rate(distribution=None):
    """One conservative number for models without a distribution.

    The validator's flat 0.02% becomes: the worst observed cell mean,
    floored at the old 0.02% and capped at 0.05% (measured worse than
    that means the execution venue is broken, not the model wrong).
    Returns None when nothing is measured yet — callers keep their
    flat default.
    """
    distribution = distribution or slippage_distribution()
    means = [
        cell["mean_bps"]
        for cell in distribution["cells"].values()
        if cell["n"] >= 5
    ]
    if not means:
        return None
    worst_bps = max(means)
    return min(0.0005, max(0.0002, worst_bps / 10000.0))
