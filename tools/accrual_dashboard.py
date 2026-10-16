"""Accrual dashboard — the three numbers the funding push is judged on.

Answers one question in one screen: **can we hit 100+ labeled rows a
week at 70%+ win rate with fee share under 10%?** — and if not, which
of the three is failing and what binds it.

Why this exists: the three numbers lived in three different places
(the learning index, the per-cell backtest exports, and the autopilot
ledger), so every read of "where are we" was a hand-made script that
died with the session that wrote it. `docs/DATA_ACCRUAL_PLAN.md` records
exactly that failure mode twice — a rate projected from a one-day
import, then a rate projected from a loop that had stopped running.
Measurement you cannot re-run is not measurement.

The three targets are fixed, operator-specified constants
(``TARGET_ROWS_PER_WEEK`` etc). This tool NEVER moves a gate and never
writes to a store; it is read-only reporting.

Definitions, so the numbers cannot drift:

* **rows/week** — labeled learning rows by close date over the trailing
  window (7 and 14 days), not lifetime/age. The lifetime rate is
  reported too, because it is the one the readiness scorecard's ETA
  uses, and the two disagree — that disagreement is information.
* **fee share** — ``summary.fee_share_of_move`` from the cell's own
  CURRENT export: fees as a percentage of the move captured. Under
  10% means the cost of trading is a minor line item, per
  `docs/GO_LIVE_2026_10_31.md`.
* **win rate** — ``summary.win_rate`` from the same export.

Usage
-----
    python -m tools.accrual_dashboard
    python -m tools.accrual_dashboard --json
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from config.win_rate_policy import EVIDENCE_DISPLAY_WIN_RATE  # noqa: E402
from core.paths import DATA_DIR  # noqa: E402

# ---------------------------------------------------------------
# The target. Operator-specified 2026-10-12: 100+ rows a week, 70%+
# win rate, good pnl, fee share under 10%.
# ---------------------------------------------------------------
TARGET_ROWS_PER_WEEK = 100.0
TARGET_WIN_RATE = EVIDENCE_DISPLAY_WIN_RATE
TARGET_FEE_SHARE = 10.0
TARGET_MIN_TRADES = 30        # M1's sample bar
TARGET_P_LEQ_ZERO = 0.20      # M1's significance bar

LEARNING_INDEX = DATA_DIR / "learning" / "index.jsonl"
AUTOPILOT_LOG = DATA_DIR / "execution" / "autopilot_runs.jsonl"
STALE_HOURS = 6.0             # the loop is called every 30-60s


def _rows_by_close_date():
    """Counter of close-date -> rows, and the total row count."""
    dates: Counter = Counter()
    total = 0
    if not LEARNING_INDEX.exists():
        return dates, total
    for line in LEARNING_INDEX.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        total += 1
        stamp = (
            record.get("closed_at")
            or record.get("time")
            or record.get("timestamp")
            or ""
        )
        dates[str(stamp)[:10]] += 1
    return dates, total


def _rate(dates, window_days, today):
    start = str(today - timedelta(days=window_days))
    count = sum(n for day, n in dates.items() if day and day >= start)
    return count, round(count * 7.0 / window_days, 1)


def _cell_rows():
    """One dict per cell export, with the three target metrics."""
    rows = []
    for path in sorted((DATA_DIR / "backtests").glob("*_latest.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        summary = data.get("summary") or {}
        if not summary or "symbol" not in data:
            continue
        trades = int(summary.get("total_trades") or 0)
        if trades <= 0:
            continue
        ci = data.get("expectancy_ci") or {}
        fee = summary.get("fee_share_of_move")
        rows.append(
            {
                "cell": f"{data.get('symbol')}_{data.get('mode')}",
                "n": trades,
                "win_rate": float(summary.get("win_rate") or 0.0),
                "fee_share": None if fee is None else float(fee),
                "expectancy": float(
                    ci.get("expectancy") if ci.get("expectancy") is not None
                    else summary.get("expectancy") or 0.0
                ),
                "prob_leq_zero": (
                    float(ci.get("prob_expectancy_leq_zero"))
                    if ci.get("prob_expectancy_leq_zero") is not None
                    else None
                ),
                "net_pnl": float(summary.get("net_pnl") or 0.0),
                "profit_factor": float(summary.get("profit_factor") or 0.0),
                "export": path.name,
            }
        )
    return rows


def _cell_verdict(cell):
    """What stops this cell contributing to the target. Never invented:
    every reason is a measured miss against a fixed threshold."""
    misses = []
    if cell["n"] < TARGET_MIN_TRADES:
        misses.append(f"n={cell['n']}<{TARGET_MIN_TRADES}")
    if cell["win_rate"] < TARGET_WIN_RATE:
        misses.append(f"WR={cell['win_rate']:.1f}<{TARGET_WIN_RATE:.0f}")
    fee = cell["fee_share"]
    if fee is None:
        misses.append("fee share unknown")
    elif fee >= TARGET_FEE_SHARE:
        misses.append(f"fee={fee:.1f}%>={TARGET_FEE_SHARE:.0f}%")
    if cell["prob_leq_zero"] is not None and (
        cell["prob_leq_zero"] > TARGET_P_LEQ_ZERO
    ):
        misses.append(
            f"P(exp<=0)={cell['prob_leq_zero']:.3f}>{TARGET_P_LEQ_ZERO}"
        )
    return misses


def _funnel():
    """Cycles, ready candidates, skip reasons, and loop liveness."""
    if not AUTOPILOT_LOG.exists():
        return {"present": False}
    cycles = 0
    ready = 0
    skips: Counter = Counter()
    latest = None
    for line in AUTOPILOT_LOG.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if "results" not in event:
            continue
        cycles += 1
        latest = event.get("ts") or latest
        for result in event.get("results") or []:
            if result.get("ready"):
                ready += 1
            if result.get("skipped"):
                skips[str(result["skipped"])[:52]] += 1
            if result.get("error"):
                skips["ERROR: " + str(result["error"])[:44]] += 1
    age_hours = None
    if latest:
        age_hours = round(
            (datetime.now(timezone.utc).timestamp() - int(latest)) / 3600, 1
        )
    return {
        "present": True,
        "cycles": cycles,
        "ready": ready,
        "skips": skips.most_common(8),
        "age_hours": age_hours,
        "stale": age_hours is not None and age_hours > STALE_HOURS,
    }


def build_dashboard():
    """Pure snapshot. No writes, no prints — the CLI owns both."""
    today = datetime.now(timezone.utc).date()
    dates, total = _rows_by_close_date()
    r7, rate7 = _rate(dates, 7, today)
    r14, rate14 = _rate(dates, 14, today)
    cells = _cell_rows()
    for cell in cells:
        cell["misses"] = _cell_verdict(cell)
        cell["meets_target"] = not cell["misses"]

    qualifying = [c for c in cells if c["meets_target"]]
    # Throughput math: closes/day needed vs the best measured day.
    per_day_needed = TARGET_ROWS_PER_WEEK / 7.0
    best_day = max(dates.values()) if dates else 0

    return {
        "target": {
            "rows_per_week": TARGET_ROWS_PER_WEEK,
            "win_rate": TARGET_WIN_RATE,
            "fee_share": TARGET_FEE_SHARE,
            "min_trades": TARGET_MIN_TRADES,
            "p_leq_zero": TARGET_P_LEQ_ZERO,
        },
        "rows": {
            "total": total,
            "last_7d": r7,
            "last_14d": r14,
            "per_week_7d": rate7,
            "per_week_14d": rate14,
            "per_day_needed": round(per_day_needed, 1),
            "best_day_ever": best_day,
            "gap_multiplier": (
                round(TARGET_ROWS_PER_WEEK / rate7, 1) if rate7 else None
            ),
        },
        "cells": cells,
        "qualifying_cells": [c["cell"] for c in qualifying],
        "funnel": _funnel(),
    }


def _print_report(dash):
    rows = dash["rows"]
    print("=" * 78)
    print(
        f"ACCRUAL DASHBOARD  — target {dash['target']['rows_per_week']:.0f} "
        f"rows/week, WR>={dash['target']['win_rate']:.0f}%, "
        f"fee share<{dash['target']['fee_share']:.0f}%"
    )
    print("=" * 78)

    print("\nROWS")
    print(f"  labeled rows on the index : {rows['total']}")
    print(
        f"  trailing 7d               : {rows['last_7d']} "
        f"-> {rows['per_week_7d']} / week"
    )
    print(
        f"  trailing 14d              : {rows['last_14d']} "
        f"-> {rows['per_week_14d']} / week"
    )
    print(f"  need per day              : {rows['per_day_needed']}")
    print(f"  best single day ever      : {rows['best_day_ever']}")
    gap = rows["gap_multiplier"]
    print(
        "  shortfall                 : "
        + (
            f"{gap}x more than the current 7-day rate"
            if gap and gap > 1
            else "AT TARGET RATE"
        )
    )

    print("\nCELLS vs (WR>=70, fee share<10%, n>=30, P(exp<=0)<=0.20)")
    header = (
        f"  {'cell':16s} {'n':>4s} {'WR%':>6s} {'fee%':>7s} "
        f"{'exp':>8s} {'P<=0':>6s}  verdict"
    )
    print(header)
    for cell in sorted(dash["cells"], key=lambda c: -c["n"]):
        fee = "  -- " if cell["fee_share"] is None else f"{cell['fee_share']:6.1f}"
        p = (
            "  -- "
            if cell["prob_leq_zero"] is None
            else f"{cell['prob_leq_zero']:6.3f}"
        )
        verdict = (
            "MEETS TARGET"
            if cell["meets_target"]
            else "; ".join(cell["misses"])
        )
        print(
            f"  {cell['cell']:16s} {cell['n']:4d} {cell['win_rate']:6.1f} "
            f"{fee} {cell['expectancy']:8.4f} {p}  {verdict}"
        )
    print(
        f"\n  cells meeting ALL three: {len(dash['qualifying_cells'])}"
        + (
            " -> " + ", ".join(dash["qualifying_cells"])
            if dash["qualifying_cells"]
            else " (the binding gap)"
        )
    )

    funnel = dash["funnel"]
    print("\nFUNNEL (live autopilot)")
    if not funnel.get("present"):
        print("  no autopilot ledger found")
    else:
        print(f"  cycles        : {funnel['cycles']}")
        print(f"  ready         : {funnel['ready']}")
        if funnel["age_hours"] is not None:
            state = "STALE — no cycles in %s h" % funnel["age_hours"]
            if funnel["stale"]:
                state += "  <-- rows only accrue while it runs"
            print(f"  last cycle    : {state}")
        for reason, count in funnel["skips"]:
            print(f"  {count:6d}  {reason}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true", help="machine output")
    args = parser.parse_args(argv)
    dash = build_dashboard()
    if args.json:
        print(json.dumps(dash, indent=2, sort_keys=True, default=str))
    else:
        _print_report(dash)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
