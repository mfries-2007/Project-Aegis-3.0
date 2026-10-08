"""Print the affordability table and the balance ladder.

    python -X utf8 -m tools.affordability_report
    python -X utf8 -m tools.affordability_report --balance 20
    python -X utf8 -m tools.affordability_report --json data/analysis/afford.json

Read-only. Writes one JSON file, touches no trading state.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.constants import DEFAULT_SYMBOLS  # noqa: E402
from learning.affordability import affordability, verdict  # noqa: E402


def _print(result):
    balance = result["balance"]
    print("=" * 78)
    print(f"AFFORDABILITY -- account balance ${balance:,.2f}")
    print("=" * 78)
    print(f"  risk per trade   {result['risk_pct'] * 100:.2f}% "
          f"(risk_engine.RiskLimits.max_risk_per_trade)")
    print()
    header = (
        f"  {'symbol':<9} {'lot':>8} {'price':>11} {'1-lot notional':>15}"
    )
    print(header)
    print("  " + "-" * (len(header) - 2))
    for row in result["rows"]:
        if row.get("error"):
            print(f"  {row['symbol']:<9} -- {row['error']}")
            continue
        print(
            f"  {row['symbol']:<9} {row['lot_size']:>8g} "
            f"${row['price']:>10,.4f} ${row['one_lot_notional']:>14,.2f}"
        )
    print()
    print("  BALANCE NEEDED FOR ONE LOT (2% risk cap), per stop width:")
    labels = []
    for row in result["rows"]:
        for label in (row.get("ladder") or {}):
            if label not in labels:
                labels.append(label)
    head = f"  {'symbol':<9}" + "".join(f" {lab:>22}" for lab in labels)
    print(head)
    print("  " + "-" * (len(head) - 2))
    for row in result["rows"]:
        if row.get("error"):
            continue
        cells = []
        for label in labels:
            entry = (row.get("ladder") or {}).get(label)
            if not entry:
                cells.append(f"{'--':>22}")
                continue
            mark = "*" if entry["affordable"] else " "
            cells.append(
                f" ${entry['min_balance_for_one_lot']:>10,.2f}"
                f"{mark:<12}"
            )
        print(f"  {row['symbol']:<9}" + "".join(cells))
    print()
    print("  * = fundable at this balance")
    print()
    print("  FEE TOLL PER TRADE (round trip / stop) -- the column that")
    print("  decides whether a strategy can pay for itself:")
    head2 = f"  {'symbol':<9}" + "".join(f" {lab:>22}" for lab in labels)
    print(head2)
    print("  " + "-" * (len(head2) - 2))
    for row in result["rows"]:
        if row.get("error"):
            continue
        cells = []
        for label in labels:
            entry = (row.get("ladder") or {}).get(label)
            toll = entry.get("fee_to_risk_R") if entry else None
            cells.append(f" {(str(toll) + 'R') if toll else '--':>22}")
        print(f"  {row['symbol']:<9}" + "".join(cells))
    print()
    print("  BALANCE LADDER -- the next milestones worth trading toward:")
    if not result["ladder"]:
        print("    every roster symbol is already fundable")
    for rung in result["ladder"]:
        print(
            f"    ${rung['balance_needed']:>10,.2f}  unlocks "
            f"{', '.join(rung['unlocks'])} at {rung['stop_label']}"
        )
    print()
    print(f"  VERDICT: {verdict(result)}")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--balance", type=float, default=2.0)
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)

    result = affordability(list(DEFAULT_SYMBOLS), balance=args.balance)
    _print(result)
    if args.json:
        os.makedirs(os.path.dirname(args.json), exist_ok=True)
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(result, handle, indent=2, sort_keys=True)
        print(f"\n  wrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
