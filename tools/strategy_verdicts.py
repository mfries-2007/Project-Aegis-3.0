"""Evidence pass: aggregate per-strategy stats from round exports and
apply the pre-registered gates (decision/strategy_gates.py).

Reads data/backtests/*_latest.json (or explicit paths), groups trades by
strategy, computes trades / WR / PF / avg R / fees / gross, and prints a
KEEP / REPAIR / RETIRE / INSUFFICIENT_EVIDENCE verdict per strategy.

Research-only: prints verdicts, changes nothing.
"""

from __future__ import annotations

import glob
import json
import os

from decision.strategy_gates import evaluate_gates, print_verdict

DEFAULT_GLOB = os.path.join("data", "backtests", "*_latest.json")


def load_export(path):
    with open(path, encoding="utf-8") as handle:
        return json.load(handle)


def aggregate_by_strategy(exports):
    """Merge trade rows across exports into per-strategy aggregates."""
    buckets = {}
    for export in exports:
        for trade in export.get("trade_summaries") or []:
            name = str(trade.get("strategy") or "UNKNOWN")
            bucket = buckets.setdefault(
                name,
                {"trades": 0, "wins": 0, "gross_win": 0.0, "gross_loss": 0.0,
                 "pnl": 0.0, "gross": 0.0, "fees": 0.0, "r_sum": 0.0},
            )
            pnl = float(trade.get("pnl") or 0.0)
            gross = float(trade.get("gross_pnl") or pnl)
            fees = float(trade.get("total_fees") or 0.0)
            r = trade.get("r_multiple")
            bucket["trades"] += 1
            bucket["pnl"] += pnl
            bucket["gross"] += gross
            bucket["fees"] += fees
            if r is not None:
                bucket["r_sum"] += float(r)
            if pnl > 0:
                bucket["wins"] += 1
                bucket["gross_win"] += pnl
            elif pnl < 0:
                bucket["gross_loss"] += -pnl
    return buckets


def stats_from_bucket(bucket):
    trades = bucket["trades"]
    gross_loss = bucket["gross_loss"]
    return {
        "trades": trades,
        "win_rate_pct": round(100.0 * bucket["wins"] / trades, 2) if trades else 0.0,
        "profit_factor": (
            round(bucket["gross_win"] / gross_loss, 4) if gross_loss > 0 else None
        ),
        "average_r": round(bucket["r_sum"] / trades, 4) if trades else None,
        "total_pnl": round(bucket["pnl"], 4),
        "gross_pnl": round(bucket["gross"], 4),
        "total_fees": round(bucket["fees"], 4),
    }


def aggregate_by_cell(exports):
    """Per strategy x regime x symbol cell aggregates.

    Symbol is a first-class dimension: the 2026-09-25 round proved it
    discriminating (Donchian +4.02 net on BTC swing vs -4.81 on ETH
    swing, identical rules), and the SOL/DOGE expansion makes
    symbol-conditioned evidence mandatory. Backward compatible: rows
    without a symbol fall under "-".
    """
    buckets = {}
    for export in exports:
        for trade in export.get("trade_summaries") or []:
            name = str(trade.get("strategy") or "UNKNOWN")
            regime = str(trade.get("regime") or "UNKNOWN")
            symbol = str(trade.get("symbol") or "-")
            bucket = buckets.setdefault(
                (name, regime, symbol),
                {"trades": 0, "wins": 0, "gross_win": 0.0, "gross_loss": 0.0,
                 "pnl": 0.0, "gross": 0.0, "fees": 0.0, "r_sum": 0.0},
            )
            pnl = float(trade.get("pnl") or 0.0)
            gross = float(trade.get("gross_pnl") or pnl)
            fees = float(trade.get("total_fees") or 0.0)
            r = trade.get("r_multiple")
            bucket["trades"] += 1
            bucket["pnl"] += pnl
            bucket["gross"] += gross
            bucket["fees"] += fees
            if r is not None:
                bucket["r_sum"] += float(r)
            if pnl > 0:
                bucket["wins"] += 1
                bucket["gross_win"] += pnl
            elif pnl < 0:
                bucket["gross_loss"] += -pnl
    return buckets


def run_cell_breakdown(exports):
    """Per-cell verdicts, sorted worst-first (the losing-cell report)."""
    buckets = aggregate_by_cell(exports)
    print("\n=== CELLS (strategy x regime x symbol), worst net first ===")
    ranked = sorted(
        buckets.items(), key=lambda item: item[1]["pnl"]
    )
    for (name, regime, symbol), bucket in ranked:
        stats = stats_from_bucket(bucket)
        report = evaluate_gates(stats)
        verdict = report["verdict"]
        print(
            f"{name:<22}{regime:<16}{symbol:<10} n={stats['trades']:<4} "
            f"WR={stats['win_rate_pct']:<6}% PF={stats['profit_factor']} "
            f"net={stats['total_pnl']:<10} fees={stats['total_fees']:<8} "
            f"-> {verdict}"
        )
        for violation in report["violated"]:
            print(f"    VIOLATED: {violation}")
    return ranked


def run(paths=None):
    files = paths or sorted(glob.glob(DEFAULT_GLOB))
    exports = [load_export(path) for path in files if os.path.exists(path)]
    if not exports:
        print(f"No round exports found ({DEFAULT_GLOB}).")
        return {}
    buckets = aggregate_by_strategy(exports)
    verdicts = {}
    print(
        f"Evidence pass over {len(exports)} export(s): "
        f"{os.path.basename(files[0])} ..."
    )
    print()
    for name in sorted(buckets):
        stats = stats_from_bucket(buckets[name])
        report = evaluate_gates(stats)
        verdicts[name] = {"stats": stats, **report}
        print_verdict(name, {"verdict": report["verdict"],
                             "violated": report["violated"],
                             "actions": report["actions"],
                             "gates": {**report["gates"], "trades": stats["trades"]}})
        print(
            f"    stats: n={stats['trades']} WR={stats['win_rate_pct']}% "
            f"PF={stats['profit_factor']} avgR={stats['average_r']} "
            f"net={stats['total_pnl']} fees={stats['total_fees']}"
        )
        print()
    run_cell_breakdown(exports)
    return verdicts


if __name__ == "__main__":
    run()
