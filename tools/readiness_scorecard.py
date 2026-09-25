"""Weekly readiness scorecard: every real-money gate, one table.

Answers "how far from micro-live are we" from the artifacts the system
already writes — no new state, only readers:

- learning rows + accrual rate      (learning index + trades/week)
- per-cell concentration            (learning/evidence.json groups)
- trainer ship gate                 (learning/model/metadata.json)
- app uptime                        (logs/learning_nightly.log days)
- round freshness                   (data/backtests/*_latest.json mtimes)
- roster verdicts                   (tools.strategy_verdicts over exports)

and prints the current ETA to micro-live from the measured accrual
rate (docs/REAL_MONEY_READINESS.md Step 7: paper phase needs >=30
trades per setup at >=80% OOS WR; the trainer gate needs hundreds of
rows). Read-only: prints a report, changes nothing.

Usage: python -m tools.readiness_scorecard [--json]
"""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR, LOG_DIR

LEARNING_INDEX = DATA_DIR / "learning" / "index.jsonl"
EVIDENCE_PATH = DATA_DIR / "learning" / "evidence.json"
MODEL_METADATA = DATA_DIR / "learning" / "model" / "metadata.json"
NIGHTLY_LOG = LOG_DIR / "learning_nightly.log"
BACKTEST_GLOB = DATA_DIR / "backtests" / "*_latest.json"

# The gates (docs/REAL_MONEY_READINESS.md, docs/DATA_ACCRUAL_PLAN.md,
# learning/model_trainer.py, learning/evidence.py):
PAPER_TRADES_PER_SETUP = 30    # Step 7 paper phase minimum per setup
PAPER_WIN_RATE = 80.0          # Step 7 OOS win-rate bar
TRAINER_MIN_ROWS = 200         # hundreds of rows before AUC can mean much
TRAINER_OOS_AUC = 0.55         # model_trainer.OOS_AUC_GATE
TRAINER_MIN_OOS_SAMPLES = 30   # model_trainer.MIN_OOS_SAMPLES
TARGET_WEEKS = 6               # the plan's window: mid-November 2026


def _age_days(mtime):
    return (time.time() - mtime) / 86400.0


def learning_rows():
    """Closed, labeled learning rows from the index."""
    if not LEARNING_INDEX.exists():
        return 0
    rows = 0
    try:
        with open(LEARNING_INDEX, encoding="utf-8") as handle:
            for line in handle:
                if line.strip():
                    rows += 1
    except OSError:
        return 0
    return rows


def accrual_rate(rows):
    """Rows/week over the span the store actually covers."""
    first = None
    try:
        with open(LEARNING_INDEX, encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError:
                    continue
                stamp = (
                    record.get("closed_at")
                    or record.get("time")
                    or record.get("opened_at")
                )
                if isinstance(stamp, str) and len(stamp) >= 10:
                    if first is None or stamp < first:
                        first = stamp
    except OSError:
        return None
    if not first or rows == 0:
        return None
    try:
        start = datetime.fromisoformat(first).replace(
            tzinfo=timezone.utc
        )
    except ValueError:
        return None
    weeks = max((datetime.now(timezone.utc) - start).days / 7.0, 1.0 / 7.0)
    return rows / weeks


def cell_concentration():
    """Evidence groups at or above the paper-phase minimum."""
    try:
        evidence = json.loads(EVIDENCE_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    groups = evidence.get("groups") or {}
    min_trades = evidence.get("minimum_trades", 50)
    at_bar = sum(
        1
        for group in groups.values()
        if (group.get("metrics") or group).get("trades", 0) >= min_trades
    )
    return {
        "groups": len(groups),
        "at_bar": at_bar,
        "min_trades": min_trades,
        "validated": (evidence.get("summary") or {}).get(
            "validated_groups"
        ),
    }


def model_state():
    try:
        meta = json.loads(MODEL_METADATA.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return {
        "oos_auc": meta.get("oos_auc"),
        "eligible_rows": meta.get("eligible_rows"),
        "ship": meta.get("ship", False),
        "trained_at": meta.get("trained_at"),
    }


def uptime_days():
    """Distinct days with a nightly-learning run (app actually ran)."""
    if not NIGHTLY_LOG.exists():
        return {"days": 0, "last": None, "span_days": None}
    days = set()
    try:
        with open(NIGHTLY_LOG, encoding="utf-8") as handle:
            for line in handle:
                try:
                    entry = json.loads(line)
                except json.JSONDecodeError:
                    continue
                at = entry.get("at") or ""
                if len(at) >= 10:
                    days.add(at[:10])
    except OSError:
        pass
    ordered = sorted(days)
    span = None
    if len(ordered) >= 2:
        d0 = datetime.fromisoformat(ordered[0])
        d1 = datetime.fromisoformat(ordered[-1])
        span = (d1 - d0).days + 1
    return {"days": len(ordered), "last": ordered[-1] if ordered else None,
            "span_days": span}


def round_freshness():
    """Age of the newest *_latest.json export, in days."""
    newest = None
    try:
        for path in Path(BACKTEST_GLOB).parent.glob("*_latest.json"):
            if newest is None or path.stat().st_mtime > newest[1]:
                newest = (path.name, path.stat().st_mtime)
    except OSError:
        return None
    if newest is None:
        return None
    return {"file": newest[0], "age_days": round(_age_days(newest[1]), 1)}


def eta_to_micro_live(rows, rate):
    """Weeks to the trainer gate at the measured accrual rate."""
    if not rate or rate <= 0:
        return None
    remaining = max(TRAINER_MIN_ROWS - rows, 0)
    return round(remaining / rate, 1)


def build_scorecard():
    """Compute the scorecard snapshot. Pure: no printing, no I/O writes.

    The one owner of the readiness math — the CLI report prints it and
    the analytics panel renders it (Phase 15), both from this snapshot.
    """
    rows = learning_rows()
    rate = accrual_rate(rows)
    cells = cell_concentration()
    model = model_state()
    uptime = uptime_days()
    rounds = round_freshness()
    eta = eta_to_micro_live(rows, rate)

    return {
        "rows": rows,
        "rate": rate,
        "cells": cells,
        "model": model,
        "uptime": uptime,
        "rounds": rounds,
        "eta_weeks": eta,
    }


def print_scorecard():
    """Print the human-readable scorecard; return the snapshot dict."""
    snapshot = build_scorecard()
    rows = snapshot["rows"]
    rate = snapshot["rate"]
    cells = snapshot["cells"] or {}
    model = snapshot["model"] or {}
    uptime = snapshot["uptime"] or {}
    rounds = snapshot["rounds"] or {}
    eta = snapshot["eta_weeks"]

    print("=" * 62)
    print("AEGIS READINESS SCORECARD —", datetime.now().strftime("%Y-%m-%d"))
    print("=" * 62)

    print(f"\nlearning rows           : {rows}  (gate: {TRAINER_MIN_ROWS}+)")
    if rate is not None:
        print(f"accrual rate            : {rate:.1f} rows/week (measured)")
    else:
        print("accrual rate            : unknown (no timestamps)")
    if cells:
        print(
            f"cells at evidence bar   : {cells['at_bar']}/{cells['groups']}"
            f"  (bar: n>={cells['min_trades']})"
        )
    if model:
        auc = model["oos_auc"]
        auc_text = f"{auc:.3f}" if isinstance(auc, (int, float)) else str(auc)
        print(
            f"trainer ship gate       : {'SHIP' if model['ship'] else 'KEEP'}"
            f"  (OOS AUC {auc_text} vs {TRAINER_OOS_AUC}; "
            f"rows {model['eligible_rows']})"
        )
    print(
        f"app uptime              : {uptime['days']} active day(s)"
        + (f", last {uptime['last']}" if uptime["last"] else "")
    )
    if rounds:
        print(
            f"latest round export     : {rounds['file']} "
            f"({rounds['age_days']}d old)"
        )

    print("\nETA to micro-live (docs/REAL_MONEY_READINESS.md Step 7):")
    if eta is None:
        print("  cannot compute: no measured accrual rate")
    elif rows >= TRAINER_MIN_ROWS:
        print(
            "  row gate MET — the binding constraint is now the paper"
            f" phase ({PAPER_TRADES_PER_SETUP} trades/setup at"
            f" {PAPER_WIN_RATE:.0f}% OOS WR)"
        )
    else:
        weeks = max(eta, 0.1)
        eta_date = datetime.now() + __import__("datetime").timedelta(
            weeks=weeks
        )
        print(
            f"  {rows} -> {TRAINER_MIN_ROWS} rows at {rate:.1f}/week"
            f" = ~{weeks:.0f} weeks -> ~{eta_date.strftime('%b %Y')}"
        )
        if weeks > TARGET_WEEKS:
            print(
                f"  behind the {TARGET_WEEKS}-week plan: uptime and symbol"
                " coverage are the levers (docs/DATA_ACCRUAL_PLAN.md)"
            )
    print()
    return snapshot


def main(argv=None):
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true",
                        help="print machine-readable JSON instead")
    args = parser.parse_args(argv)
    snapshot = print_scorecard()
    if args.json:
        print(json.dumps(snapshot, indent=2, default=str))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
