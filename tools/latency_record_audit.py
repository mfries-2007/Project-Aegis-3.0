"""
What does the REAL latency record say, and where does it actually go?

Two questions this answers that a synthetic profile cannot:

  1. What latency does the system actually record end to end, and how
     much of it is OUR compute versus the exchange?
  2. Are the latency fields trustworthy? The journal already contains a
     visibly broken value (`ack_to_fill_ms` in the -1.36e9 range, which
     is a clock-unit bug), and a broken timing instrument produces a
     confident wrong answer — the exact failure this repo keeps
     rediscovering.

Read-only.
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from core.paths import DATA_DIR

LATENCY_PATH = DATA_DIR / "execution" / "demo_latency.jsonl"


def main():
    rows = []
    try:
        with open(LATENCY_PATH, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError as error:
        print("cannot read:", error)
        return

    print(f"records: {len(rows):,}   file: {LATENCY_PATH}\n")
    print("=" * 74)
    print("WHAT IS RECORDED")
    print("=" * 74)

    fields = Counter()
    for row in rows:
        for name in (row.get("latency_ms") or {}):
            fields[name] += 1
    for name, count in fields.most_common():
        print(f"  {count:5,}  {name}")

    print("\n" + "=" * 74)
    print("MEASURED VALUES, AND WHETHER THEY ARE BELIEVABLE")
    print("=" * 74)

    for name in ("pretrade_guards_ms", "submit_roundtrip_ms",
                 "decision_to_ack_ms", "ack_to_fill_ms",
                 "decision_to_fill_ms", "decision_to_tick_ms"):
        values = [
            float(r["latency_ms"][name])
            for r in rows
            if isinstance((r.get("latency_ms") or {}).get(name), (int, float))
        ]
        if not values:
            print(f"\n  {name}: NEVER MEASURED (null in every record)")
            continue
        ordered = sorted(values)
        median = statistics.median(ordered)
        negatives = [v for v in values if v < 0]
        print(f"\n  {name}: n={len(values):,}")
        print(f"    median {median:.3f} ms   min {ordered[0]:.3f}   "
              f"max {ordered[-1]:.3f}")
        if negatives:
            print(f"    !! {len(negatives):,} NEGATIVE values "
                  f"(worst {min(negatives):,.0f})")
            print(f"       A latency cannot be negative. This field is")
            print(f"       computing a DIFFERENCE BETWEEN INCOMPATIBLE CLOCKS")
            print(f"       (epoch seconds vs epoch milliseconds, most likely)")

    print("\n" + "=" * 74)
    print("WHAT THIS MEANS FOR THE 'MICROSECONDS' GOAL")
    print("=" * 74)

    guards = [
        float(r["latency_ms"]["pretrade_guards_ms"]) for r in rows
        if isinstance((r.get("latency_ms") or {}).get("pretrade_guards_ms"),
                      (int, float))
    ]
    submit = [
        float(r["latency_ms"]["submit_roundtrip_ms"]) for r in rows
        if isinstance((r.get("latency_ms") or {}).get("submit_roundtrip_ms"),
                      (int, float))
    ]
    if guards:
        print(f"\n  pre-trade guards (ALL risk/safety checks): "
              f"{statistics.median(guards):.3f} ms")
    if submit:
        print(f"  exchange submit round-trip (network):  "
              f"{statistics.median(submit):.3f} ms")
    print()
    print("  The measured decision->ack field is NULL in every record, so")
    print("  the ONE number that would answer the question is not being")
    print("  captured. The sub-millisecond numbers above are the parts we")
    print("  control; the network figures are not ours to optimise.")
    return rows


if __name__ == "__main__":
    main()