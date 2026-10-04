"""Demo autopilot report — trades taken, and how long they took.

The demo autopilot is intended to supersede paper trading, so this
report leads with LATENCY: how long after the final decision did the
order reach the exchange, and where that time went. Win rate is
secondary — an edge that arrives four seconds late is a different
product from the same edge arriving in 300ms.

Reads two append-only files:
  data/execution/demo_trades.jsonl    what was traded (ENTRY/BRACKET/...)
  data/execution/demo_latency.jsonl   the timing records (execution.latency)

Usage:
    python -m tools.demo_autopilot_report
    python -m tools.demo_autopilot_report --limit 20
    python -m tools.demo_autopilot_report --by-strategy
"""

from __future__ import annotations

import argparse
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from execution.latency import (  # noqa: E402
    SEGMENTS,
    load_records as load_latency,
    summarise,
)
from core.paths import DATA_DIR  # noqa: E402
import json  # noqa: E402

TRADES_PATH = DATA_DIR / "execution" / "demo_trades.jsonl"

SEGMENT_LABELS = {
    "decision_to_tick_ms": "decision -> autopilot",
    "pretrade_guards_ms": "pre-trade reads/gates",
    "submit_roundtrip_ms": "submit round trip",
    "decision_to_ack_ms": "DECISION -> ACK (headline)",
    "ack_to_fill_ms": "ack -> fill",
}


def load_trades(path=TRADES_PATH):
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


def _pct(values, q):
    if not values:
        return None
    ordered = sorted(values)
    index = min(len(ordered) - 1, int(len(ordered) * q))
    return ordered[index]


def print_budget(records):
    """The gate verdict: is the order arriving inside the window where
    the signal is still worth taking?"""
    from execution.latency_budget import evaluate

    verdict = evaluate(records)
    print()
    print("=" * 72)
    print("LATENCY BUDGET GATE")
    print("=" * 72)
    print(f"  status        : {verdict['status']}")
    print(f"  budget        : OK <= {verdict['ok_ms']:.0f}ms, "
          f"WARN <= {verdict['budget_ms']:.0f}ms, BREACH above")
    if verdict["samples"]:
        print(f"  samples       : {verdict['samples']}")
        print(f"  p50 / p95     : {verdict['p50_ms']:.1f} / "
              f"{verdict['p95_ms']:.1f} ms")
        print(f"  breaches      : {verdict['breaches']} "
              f"({verdict['breach_pct']}%)")
    print(f"  verdict       : {verdict['message']}")
    print()
    print("  Judged on p95, not the mean: a 90ms median with a 3s tail")
    print("  loses edges in exactly the conditions it trades most. The")
    print("  gate warns and records; it never blocks a trade.")


def print_latency(records):
    print("=" * 72)
    print("DECISION LATENCY (ms)")
    print("=" * 72)
    if not records:
        print("  No latency records yet. They are written on the first")
        print("  autopilot ENTRY that reaches the exchange.")
        return

    print(f"  records: {len(records)}")
    print()
    print(
        f"  {'segment':<24}{'n':>4}{'p50':>10}{'p95':>10}"
        f"{'max':>10}{'mean':>10}"
    )
    for key in SEGMENTS:
        values = [
            float(r["latency_ms"][key])
            for r in records
            if isinstance(r.get("latency_ms"), dict)
            and r["latency_ms"].get(key) is not None
        ]
        label = SEGMENT_LABELS.get(key, key)
        if not values:
            print(f"  {label:<24}{0:>4}{'--':>10}{'--':>10}{'--':>10}{'--':>10}")
            continue
        print(
            f"  {label:<24}{len(values):>4}"
            f"{_pct(values, 0.50):>10.1f}{_pct(values, 0.95):>10.1f}"
            f"{max(values):>10.1f}{sum(values)/len(values):>10.1f}"
        )

    print()
    print("  Reading: 'DECISION -> ACK' is the number that matters - how")
    print("  long after the final decision the exchange acknowledged the")
    print("  order. 'pre-trade reads/gates' is pure local overhead we")
    print("  control; if it is large it is waste, since the position")
    print("  read runs on every tick whether or not we trade.")


def print_by_dimension(records, key_fn, title):
    buckets = defaultdict(list)
    for r in records:
        seg = r.get("latency_ms") or {}
        if seg.get("decision_to_ack_ms") is None:
            continue
        buckets[key_fn(r)].append(float(seg["decision_to_ack_ms"]))
    if not buckets:
        return
    print()
    print("=" * 72)
    print(f"{title} — decision->ack p50 / p95 (ms)")
    print("=" * 72)
    for key, values in sorted(
        buckets.items(), key=lambda kv: -sum(kv[1]) / len(kv[1])
    ):
        print(
            f"  {str(key):<26}{len(values):>4}"
            f"{_pct(values, 0.50):>10.1f}{_pct(values, 0.95):>10.1f}"
        )


def print_trades(trades, limit=20):
    print()
    print("=" * 72)
    print("AUTOPILOT TRADES")
    print("=" * 72)
    entries = [t for t in trades if t.get("event") == "ENTRY"]
    if not entries:
        print("  No autopilot ENTRY records yet.")
        return

    by_symbol = Counter(t.get("symbol") for t in entries)
    by_strategy = Counter(t.get("strategy") for t in entries)
    by_side = Counter(t.get("side") for t in entries)
    by_state = Counter(t.get("state") for t in entries)

    print(f"  entries: {len(entries)}")
    print()
    print("  by symbol:")
    for key, count in by_symbol.most_common():
        print(f"    {str(key):<12}{count:>5}")
    print("  by strategy:")
    for key, count in by_strategy.most_common():
        print(f"    {str(key):<24}{count:>5}")
    print("  by side:")
    for key, count in by_side.most_common():
        print(f"    {str(key):<12}{count:>5}")
    print("  exchange state at submit:")
    for key, count in by_state.most_common():
        print(f"    {str(key):<12}{count:>5}")
    if by_state.get("closed"):
        print()
        print("    note: 'closed' on a MARKET order means it filled - the")
        print("    order closed because it executed, not because it was")
        print("    rejected. A 'closed' on a LIMIT order would be a")
        print("    different story; this path submits market orders.")

    print()
    print(f"  last {min(limit, len(entries))} entries:")
    print(
        f"    {'at':<28}{'symbol':<10}{'side':<6}"
        f"{'entry':>12}{'order':>14}"
    )
    for trade in entries[-limit:]:
        print(
            f"    {str(trade.get('at')):<28}"
            f"{str(trade.get('symbol')):<10}"
            f"{str(trade.get('side')):<6}"
            f"{_num(trade.get('entry')):>12}"
            f"{str(trade.get('order_id')):>14}"
        )


def _num(value):
    try:
        return f"{float(value):,.2f}"
    except (TypeError, ValueError):
        return "--"


def print_coverage(trades, latency):
    """Be explicit about what is NOT measured yet.

    A latency report that silently omits a segment reads as "that
    segment was zero". Silence here means "we have no idea".
    """
    print()
    print("=" * 72)
    print("COVERAGE / KNOWN GAPS")
    print("=" * 72)
    entries = [t for t in trades if t.get("event") == "ENTRY"]
    stamped = sum(
        1 for t in entries if t.get("decided_at_epoch_ms") is not None
    )
    print(f"  autopilot entries logged      : {len(entries)}")
    print(f"  ...carrying a decision stamp  : {stamped}")
    print(f"  latency records on disk       : {len(latency)}")

    filled = sum(
        1
        for r in latency
        if (r.get("latency_ms") or {}).get("ack_to_fill_ms") is not None
    )
    if latency and filled == 0:
        print()
        print("  ack->fill is null on every record: ack is not fill. The")
        print("  recorder observes the FILL on a later poll, and that")
        print("  link is not yet wired. Until it is, treat the headline")
        print("  as decision->ACK, which is a lower bound on the true")
        print("  decision->fill.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=20,
                        help="how many recent entries to list")
    parser.add_argument("--by-strategy", action="store_true",
                        help="break latency down per strategy")
    parser.add_argument("--by-symbol", action="store_true",
                        help="break latency down per symbol")
    args = parser.parse_args(argv)

    trades = load_trades()
    latency = load_latency()

    print_latency(latency)
    print_budget(latency)
    print_by_dimension(latency, lambda r: r.get("symbol"), "BY SYMBOL") \
        if args.by_symbol else None
    print_by_dimension(latency, lambda r: r.get("strategy"),
                       "BY STRATEGY") if args.by_strategy else None
    print_trades(trades, limit=args.limit)
    print_coverage(trades, latency)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())