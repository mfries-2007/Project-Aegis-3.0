"""
Backtest vs paper-trading evidence comparison (Phase 9).

Joins two independent evidence populations so neither silently stands in
for the other:

- backtest evidence: chronological walk-forward + per-strategy results
  from backtesting/walk_forward.py over historical candles;
- paper evidence: per strategy|regime evidence from
  learning/evidence.py over realized paper trades (learning records).

The comparison reports both sides with their own sample sizes and gate
status, and computes an agreement verdict per strategy|regime: both
positive, one-sided, or conflicting. Nothing here changes live thresholds
— output is for human review (Rules.md).
"""

import json
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

COMPARISON_PATH = DATA_DIR / "learning" / "backtest_paper_comparison.json"

# Above this sample a population's evidence is taken seriously.
RELIABLE_MINIMUM = 30


def _flag(metrics, minimum):
    if not metrics:
        return "NO DATA"
    if metrics.get("trades", 0) < minimum:
        return "LOW SAMPLE"
    if metrics.get("expectancy", 0) > 0:
        return "POSITIVE"
    return "NEGATIVE"


def compare_evidence(backtest_report, paper_evidence,
                     minimum=RELIABLE_MINIMUM):
    """
    Build the comparison table.

    backtest_report: walk_forward.run_walk_forward output (may be
      insufficient-data; that is reported honestly).
    paper_evidence: learning.evidence.build_evidence output.
    """
    backtest_strategies = _backtest_strategy_table(backtest_report)
    paper_groups = paper_evidence.get("groups", {})

    rows = []
    all_keys = set(backtest_strategies) | set(paper_groups)
    for key in sorted(all_keys):
        backtest_entry = backtest_strategies.get(key)
        paper_entry = paper_groups.get(key)
        backtest_flag = _flag(backtest_entry, minimum)
        paper_flag = (
            "NO DATA" if paper_entry is None
            else _flag(
                {
                    "trades": paper_entry.get("trades", 0),
                    "expectancy": paper_entry.get("expectancy", 0),
                },
                minimum,
            )
        )
        rows.append(
            {
                "strategy_regime": key,
                "backtest": {
                    "trades": (backtest_entry or {}).get("trades", 0),
                    "win_rate": (backtest_entry or {}).get("win_rate", 0.0),
                    "expectancy": (backtest_entry or {}).get("expectancy", 0.0),
                    "flag": backtest_flag,
                },
                "paper": {
                    "trades": (paper_entry or {}).get("trades", 0),
                    "win_rate": (paper_entry or {}).get("win_rate", 0.0),
                    "expectancy": (paper_entry or {}).get("expectancy", 0.0),
                    "flag": paper_flag,
                },
                "agreement": _agreement(backtest_flag, paper_flag),
            }
        )

    agreements = [row["agreement"] for row in rows]
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(
            timespec="seconds"
        ),
        "minimum_reliable_trades": minimum,
        "rows": rows,
        "summary": {
            "strategy_regimes": len(rows),
            "both_positive": agreements.count("BOTH POSITIVE"),
            "conflicting": agreements.count("CONFLICTING"),
            "insufficient_backtest_data": not backtest_report.get(
                "sufficient", False
            ),
            "backtest_note": backtest_report.get("note", ""),
        },
    }


def _backtest_strategy_table(backtest_report):
    """strategy|regime -> aggregate OOS metrics from the fold table."""
    table = {}
    if not backtest_report.get("sufficient"):
        return table
    for row in backtest_report.get("fold_table", []):
        for regime_key, stats in sorted(
            (row.get("oos_regimes") or {}).items()
        ):
            entry = table.setdefault(
                regime_key,
                {"trades": 0, "wins": 0, "pnl": 0.0},
            )
            entry["trades"] += stats.get("trades", 0)
            entry["wins"] += stats.get("wins", 0)
            entry["pnl"] += stats.get("pnl", 0.0)
    result = {}
    for key, entry in table.items():
        trades = entry["trades"]
        result[key] = {
            "trades": trades,
            "win_rate": round(entry["wins"] / trades * 100, 2) if trades else 0.0,
            "expectancy": round(entry["pnl"] / trades, 8) if trades else 0.0,
        }
    return result


def _agreement(backtest_flag, paper_flag):
    if backtest_flag in ("NO DATA", "LOW SAMPLE") or paper_flag in (
        "NO DATA",
        "LOW SAMPLE",
    ):
        return "INSUFFICIENT DATA"
    if backtest_flag == "POSITIVE" and paper_flag == "POSITIVE":
        return "BOTH POSITIVE"
    if backtest_flag != paper_flag:
        return "CONFLICTING"
    return "BOTH NEGATIVE"


def save_comparison(comparison, destination=None):
    destination = Path(destination) if destination else COMPARISON_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(comparison, indent=2, sort_keys=True), encoding="utf-8"
    )
    return destination


def print_comparison(comparison, _print=None):
    emit = _print or print
    summary = comparison["summary"]
    emit(
        f"Backtest vs paper comparison: {summary['strategy_regimes']} "
        f"strategy|regime rows (minimum {comparison['minimum_reliable_trades']} "
        f"trades per side for a verdict)"
    )
    if summary.get("insufficient_backtest_data"):
        emit(f"  backtest side: {summary.get('backtest_note', 'insufficient data')}")
    for row in comparison["rows"]:
        bt = row["backtest"]
        pp = row["paper"]
        emit(
            f"  {row['strategy_regime']}: "
            f"backtest {bt['trades']}t/{bt['win_rate']}% [{bt['flag']}] vs "
            f"paper {pp['trades']}t/{pp['win_rate']}% [{pp['flag']}] "
            f"-> {row['agreement']}"
        )
