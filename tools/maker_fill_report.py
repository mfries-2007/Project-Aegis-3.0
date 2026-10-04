"""Maker fill-rate and fee-drag report, from the recorded event log.

WHY THIS EXISTS
---------------
The maker entry path (app/services/maker_rest_service.py) runs
post-only on the demo testnet when AEGIS_MAKER_ENTRY=1. Whether that
is worth running is not answerable from fees alone: the maker rate is
0.02% against 0.059% taker, but only orders that actually REST get
that rate. A post-only order that is never touched, and is then
cancelled, has saved nothing -- it has spent a slot and taken the
opportunity cost of not being in the market.

So the question is empirical: of the rests placed, what fraction
filled, and what was the realised fee drag against the taker
baseline the other instance is running?

READS
-----
data/execution/maker_events.jsonl (or --path), written by
MakerRestService._record. Event vocabulary, straight from the service:

    REST_PLACED             a post-only order went onto the book
    REST_FILLED             it traded
    REST_CANCELLED_TIMEOUT  never touched within MAKER_REST_TIMEOUT_TICKS
    REST_CANCELLED_CROSSED  price violated the level (take-if-crossed)
    REST_CANCELLED_DISARMED the execution layer was disarmed
    TAKER_FALLBACK          gave up on maker and crossed the spread
    MISSED_OPPORTUNITY      price moved past the level untraded

HONEST LIMITS, STATED UP FRONT
------------------------------
  * This reports what was OBSERVED. With no rests placed yet it says
    so and exits non-zero rather than printing a confident 0%.
  * Fill rate is not an edge. A 90% fill rate on a strategy that
    loses money is still a losing strategy; the fee saving only
    changes whether a marginal one clears its costs.
  * Every figure is DEMO/testnet. Testnet liquidity and fills are not
    live-market fills. Treat this as a smoke test of the plumbing and
    a directional read on fill behaviour, NOT as a P&L estimate.

Usage:
    python -X utf8 -m tools.maker_fill_report
    python -X utf8 -m tools.maker_fill_report --path data_instances/demo/data/execution/maker_events.jsonl
"""

import argparse
import json
import os
from collections import Counter, defaultdict

# Delta Exchange, incl. 18% GST (config/instruments.py).
MAKER_RATE = 0.0002 * 1.18
TAKER_RATE = 0.0005 * 1.18

# An order still resting has not resolved. Counting it as unfilled
# would understate fill rate and overstate the failure case.
TERMINAL = {
    "REST_FILLED",
    "REST_CANCELLED_TIMEOUT",
    "REST_CANCELLED_CROSSED",
    "REST_CANCELLED_DISARMED",
    "MISSED_OPPORTUNITY",
}


def load(path):
    events = []
    if not os.path.exists(path):
        return events
    with open(path, "r", encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and row.get("event"):
                events.append(row)
    return events


def resolve(events):
    """Pair each REST_PLACED with its outcome by order_id."""
    placed, outcome = {}, {}
    for row in events:
        name = row["event"]
        oid = row.get("order_id")
        if name == "REST_PLACED":
            if oid is not None:
                placed[oid] = row
        elif name in TERMINAL or name == "TAKER_FALLBACK":
            if oid is not None and oid not in outcome:
                outcome[oid] = name
    return placed, outcome


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--path", default="data/execution/maker_events.jsonl")
    parser.add_argument("--notional", type=float, default=1000.0,
                        help="notional per order, for the fee-drag figure")
    args = parser.parse_args(argv)

    events = load(args.path)
    print("=" * 74)
    print("MAKER FILL-RATE AND FEE-DRAG REPORT")
    print("=" * 74)
    print(f"source: {args.path}")

    if not events:
        print("\n  NO EVENTS RECORDED.")
        print("  The maker path has not placed a rest yet. That means one of:")
        print("    - the demo instance is not running with AEGIS_MAKER_ENTRY=1")
        print("    - it is running but the execution layer is disarmed")
        print("      (the rest lifecycle requires is_active())")
        print("    - no strategy has signalled an entry yet")
        print("\n  Nothing to report. This is NOT a 0% fill rate.")
        return 1

    counts = Counter(row["event"] for row in events)
    print(f"\n  {len(events)} events since {events[0].get('at')}\n")
    for name, n in sorted(counts.items(), key=lambda kv: -kv[1]):
        print(f"    {name:<26} {n:>5}")

    placed, outcome = resolve(events)
    resolved = {oid: outcome[oid] for oid in outcome if oid in placed}
    still_open = [oid for oid in placed if oid not in outcome]

    print("\n" + "-" * 74)
    print("FILL RATE  (resolved rests only)")
    print("-" * 74)
    if not resolved:
        print(f"  {len(placed)} rests placed, 0 resolved yet "
              f"({len(still_open)} still open).")
        print("  No fill rate is computable until rests reach a terminal state.")
        return 1

    fills = sum(1 for v in resolved.values() if v == "REST_FILLED")
    total = len(resolved)
    rate = fills / total * 100.0
    print(f"  rests placed          {len(placed):>6}")
    print(f"  resolved              {total:>6}   ({len(still_open)} still open)")
    print(f"  FILLED                {fills:>6}   {rate:>5.1f}%")

    cancelled = Counter(v for v in resolved.values() if v != "REST_FILLED")
    if cancelled:
        print("\n  why the rest of them did not fill:")
        for name, n in cancelled.most_common():
            print(f"    {name:<26} {n:>5}  ({n / total * 100:>4.1f}%)")
        # The two that mean "the level was wrong", not "unlucky".
        wrong = (cancelled.get("REST_CANCELLED_CROSSED", 0)
                 + cancelled.get("MISSED_OPPORTUNITY", 0))
        if wrong:
            print(f"\n    {wrong} of {total} rests failed because price crossed the")
            print(f"    level instead of touching it ({wrong / total * 100:.1f}%).")
            print("    That is a PLACEMENT problem -- the level is too far from")
            print("    the market -- not a fill problem. Widening the tolerance")
            print("    trades more fills for more adverse selection.")

    print("\n" + "-" * 74)
    print(f"FEE DRAG  (on {args.notional:,.0f} notional per order)")
    print("-" * 74)
    maker_fee = args.notional * MAKER_RATE
    taker_fee = args.notional * TAKER_RATE
    saved = taker_fee - maker_fee
    print(f"  taker  {TAKER_RATE * 100:.4f}%   {taker_fee:>9.4f} per order")
    print(f"  maker  {MAKER_RATE * 100:.4f}%   {maker_fee:>9.4f} per order")
    print(f"  saved  {saved * 100:.3f}% of notional   {saved:>9.4f} per FILLED order")

    # What the non-fills cost. A cancelled rest saved nothing and,
    # if it also missed the trade, cost the edge it was meant to take.
    missed = cancelled.get("MISSED_OPPORTUNITY", 0)
    if total:
        print(f"\n  across {total} resolved rests: {fills} filled "
              f"({rate:.1f}%), {total - fills} did not.")
        print(f"  fee saving actually banked: "
              f"{saved * fills:>9.4f}")
        if missed:
            print(f"  {missed} missed the opportunity entirely -- the saving on")
            print(f"  those is {saved * missed:.4f}, and they earned nothing.")

    print("\n" + "=" * 74)
    print("Reminder: demo/testnet fills are not live fills, and a better fill")
    print("rate is not a better strategy. This measures the plumbing.")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())