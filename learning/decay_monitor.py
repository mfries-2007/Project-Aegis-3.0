"""Strategy decay monitor — are edges fading, cell by cell?

The evidence table (learning/evidence.py) answers "does this
strategy|regime cell win overall?" — a lifetime average. It cannot see
an edge dying: a cell that made money for two months and bleeds now
still shows a positive lifetime expectancy until the losses outnumber
the old wins. This module asks the sharper question every nightly run:
**is the recent slice worse than the older slice of the same cell?**

Method (mirrors learning/drift_monitor.py's split logic):

- Each strategy|regime cell's records are sorted by closed_at.
- Reference slice = the older (1 - RECENT_FRACTION); recent slice = the
  newest RECENT_FRACTION (floored at MIN_RECENT_TRADES).
- Expectancy (mean net PnL per trade) per slice; the comparison is
  within-cell, so price scale cancels.

Verdicts (pre-registered thresholds — set before any cell was scored,
same discipline as decision/strategy_gates.py):

- FADING   recent expectancy <= 0 while the reference was positive
           (the edge's sign flipped).
- WATCH    recent expectancy still positive but less than half the
           reference's (the edge is halving).
- IMPROVED reference was non-positive, recent is positive
           (informational only — dampen-only philosophy never rewards).
- STABLE   no material change.
- LOW SAMPLE fewer than MIN_CELL_TRADES records: no verdict possible.

The decision-time consumer (decision/decay_gate.py) turns FADING into a
dampen-only confidence multiplier; monitoring here never mutates
execution state itself.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

DECAY_REPORT_PATH = DATA_DIR / "learning" / "decay_report.json"

# A cell needs this many records before any decay verdict means anything.
MIN_CELL_TRADES = 12
# The recent slice needs at least this many records to speak.
MIN_RECENT_TRADES = 5
RECENT_FRACTION = 0.35

# WATCH fires when the recent expectancy keeps its sign but drops below
# this fraction of the reference expectancy (the edge halved).
DECAY_DROP_FRACTION = 0.5

MULTIPLIERS = {
    "FADING": 0.85,
    "WATCH": 0.95,
    "IMPROVED": 1.0,   # dampen-only: recovery earns nothing automated
    "STABLE": 1.0,
    "LOW SAMPLE": 1.0,
}
HISTORY_LIMIT = 90


def _utc_now_iso():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _expectancy(records):
    """Mean net PnL per record; None when there is nothing to average."""
    pnls = [float(r.get("pnl") or 0.0) for r in records]
    if not pnls:
        return None, 0
    return sum(pnls) / len(pnls), len(pnls)


def _closed_at_key(record):
    """Chronological sort key; undated records sort first (oldest)."""
    value = record.get("closed_at")
    return str(value or "")


def check_cell(records):
    """Decay verdict for one strategy|regime cell's records.

    Records are sorted internally, so callers may pass them in any
    order. Returns (verdict, detail_dict). Never raises.
    """
    try:
        ordered = sorted(records, key=_closed_at_key)
        total = len(ordered)
        if total < MIN_CELL_TRADES:
            return "LOW SAMPLE", {
                "total": total,
                "note": f"cell has {total} records (< {MIN_CELL_TRADES})",
            }

        recent_count = max(
            MIN_RECENT_TRADES, int(round(total * RECENT_FRACTION))
        )
        if recent_count >= total:
            return "LOW SAMPLE", {
                "total": total,
                "note": "recent window covers the whole cell",
            }

        reference = ordered[: total - recent_count]
        recent = ordered[total - recent_count :]

        ref_exp, ref_n = _expectancy(reference)
        rec_exp, rec_n = _expectancy(recent)

        detail = {
            "total": total,
            "reference_expectancy": round(ref_exp, 8),
            "reference_trades": ref_n,
            "recent_expectancy": round(rec_exp, 8),
            "recent_trades": rec_n,
            "expectancy_delta": round(rec_exp - ref_exp, 8),
        }

        if ref_exp > 0 and rec_exp <= 0:
            return "FADING", detail
        if ref_exp > 0 and rec_exp < DECAY_DROP_FRACTION * ref_exp:
            return "WATCH", detail
        if ref_exp <= 0 and rec_exp > 0:
            return "IMPROVED", detail
        return "STABLE", detail
    except Exception as error:  # noqa: BLE001 - research must not crash nightly
        return "LOW SAMPLE", {"note": f"decay check failed: {error}"}


def check_records(records):
    """
    Decay report across every strategy|regime|symbol cell in the store.

    DATA-COLLECTION TRADES ARE EXCLUDED (2026-10-03)
    -------------------------------------------------
    Collection-mode trades are taken deliberately without the fee wall
    (decision/collection_mode.py). This report is what decision/
    decay_gate.py reads to dampen live candidates, so including them
    would let trades that were chosen for ignoring the economics
    suppress the strategies that actually respect them.

    Filtered here, at the consumer, for the same reason as
    learning/evidence.py: a filter at the loader is one new caller away
    from being bypassed, and this report decides whether real money
    takes a trade.
    """
    from decision.collection_mode import strip_collection

    records = strip_collection(records)

    report = {
        "generated_at": _utc_now_iso(),
        "evaluated": False,
        "cells": {},
        "fading": [],
        "watch": [],
        "improved": [],
        "summary": {},
    }
    try:
        groups = {}
        for record in records:
            strategy = str(record.get("strategy") or "unknown")
            regime = str(record.get("regime") or "unknown")
            symbol = str(record.get("symbol") or "unknown")
            groups.setdefault(
                f"{strategy}|{regime}|{symbol}", []
            ).append(record)

        counts = {}
        for key, cell_records in sorted(groups.items()):
            verdict, detail = check_cell(cell_records)
            detail["verdict"] = verdict
            detail["multiplier"] = MULTIPLIERS[verdict]
            report["cells"][key] = detail
            counts[verdict] = counts.get(verdict, 0) + 1
            if verdict == "FADING":
                report["fading"].append(key)
            elif verdict == "WATCH":
                report["watch"].append(key)
            elif verdict == "IMPROVED":
                report["improved"].append(key)

        report["evaluated"] = True
        report["summary"] = {
            "cells": len(groups),
            **{f"count_{k.lower().replace(' ', '_')}": v
               for k, v in sorted(counts.items())},
        }
        if report["fading"]:
            report["note"] = f"fading cells: {', '.join(report['fading'])}"
        elif report["watch"]:
            report["note"] = f"watch cells: {', '.join(report['watch'])}"
        else:
            report["note"] = "no decay detected"
        return report
    except Exception as error:  # noqa: BLE001 - never break the nightly job
        report["note"] = f"decay scan failed: {error}"
        return report


def save_decay_report(report, path=None):
    """Persist {latest, history} with a capped history (drift-report style)."""
    path = Path(path) if path else DECAY_REPORT_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    history = data.get("history", [])
    history.append(dict(report))
    data["latest"] = report
    data["history"] = history[-HISTORY_LIMIT:]
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True), encoding="utf-8"
    )
    return path


def load_latest(path=None):
    """Latest decay report, or None when absent/unreadable."""
    path = Path(path) if path else DECAY_REPORT_PATH
    if not path.exists():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8")).get("latest")
    except (OSError, ValueError):
        return None


def print_decay_report(report, _print=None):
    """Human-readable one-line-per-cell summary for tools and logs."""
    emit = _print or print
    summary = report.get("summary") or {}
    emit(
        f"Strategy decay: {summary.get('cells', 0)} cells | "
        f"{len(report.get('fading') or [])} fading | "
        f"{len(report.get('watch') or [])} watch"
    )
    for key, cell in (report.get("cells") or {}).items():
        if cell.get("verdict") == "LOW SAMPLE":
            continue
        emit(
            f"  {key}: {cell['verdict']} "
            f"ref {cell.get('reference_expectancy', 0):.4f} -> "
            f"recent {cell.get('recent_expectancy', 0):.4f} "
            f"(n {cell.get('reference_trades')}/{cell.get('recent_trades')})"
        )
