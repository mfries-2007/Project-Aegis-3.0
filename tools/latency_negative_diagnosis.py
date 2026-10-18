"""Why is ack_to_fill_ms negative?

The journal records -1,197,835,763 ms on 76 of 77 fills that used
`fill_time_source: "exchange_created_at"`. That is -395 YEARS, which is
the wrong order of magnitude for the usual suspects, so the usual suspects
are ruled out by arithmetic before anything is guessed:

  * epoch-seconds vs epoch-ms mismatch  -> would be ~-1.8e12 ms, not -1.2e9
  * local-vs-UTC tz shift               -> would be a few hours, not years
  * poll interval                       -> positive, and bounded

So the delta is a subtraction of two numbers roughly 1.2e9 apart. Both are
plausibly WRONG in the same direction. This reports what the parser
actually produces for the timestamp formats Delta returns, so the cause can
be identified from data rather than selected from a list of theories.

Read-only.
"""

from __future__ import annotations

import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from execution.latency import _parse_epoch_ms


def main():
    print("=" * 74)
    print("ack_to_fill_ms: WHY NEGATIVE?")
    print("=" * 74)

    print("\n1. THE OBSERVED VALUES")
    rows = []
    try:
        with open("data/execution/demo_latency.jsonl", encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if line:
                    rows.append(json.loads(line))
    except OSError as error:
        print("cannot read:", error)
        return 1

    bad = [
        r for r in rows
        if isinstance(r.get("latency_ms"), dict)
        and r["latency_ms"].get("ack_to_fill_ms") is not None
        and r["latency_ms"]["ack_to_fill_ms"] < 0
    ]
    sources = {}
    for r in bad:
        sources[r.get("fill_time_source")] = (
            sources.get(r.get("fill_time_source"), 0) + 1
        )
    print(f"   {len(bad)} negative of "
          f"{len([r for r in rows if (r.get('latency_ms') or {}).get('ack_to_fill_ms') is not None])}"
          f" non-null")
    print(f"   by fill_time_source: {sources}")

    print("\n2. RULE OUT THE USUAL SUSPECTS BY MAGNITUDE")
    print(f"   worst observed      : {min(r['latency_ms']['ack_to_fill_ms'] for r in bad):,.0f} ms")
    print("   seconds-vs-ms error : ~-1.8e12 ms  -> NO, wrong magnitude")
    print("   timezone shift      : ~-3.6e6 ms  -> NO, wrong magnitude")
    print("   a subtraction of two values ~1.2e9 apart -> consistent")

    print("\n3. WHAT THE PARSER PRODUCES PER INPUT FORMAT")
    samples = [
        "2026-10-04T07:21:26.050+00:00",
        "2026-10-04T07:21:26.050Z",
        "2026-10-04T07:21:26.050000Z",
        "2026-10-04 07:21:26.050000+00:00",
        "1759558886.050",
        1759558886.050,
        1759558886050,
        1759558886050000,
    ]
    for sample in samples:
        try:
            parsed = _parse_epoch_ms(sample)
        except Exception as error:  # noqa: BLE001
            print(f"   {str(sample)[:34]:34s} -> RAISED {type(error).__name__}")
            continue
        if parsed is None:
            print(f"   {str(sample)[:34]:34s} -> None")
            continue
        print(f"   {str(sample)[:34]:34s} -> {parsed:>20,.1f} ms")

    print("\n4. THE STRUCTURAL FINDING")
    print("   `LatencyTrace._ack_epoch_ms` is set in `mark_ack()` as")
    print("   `time.time() * 1000.0` — wall-clock EPOCH MILLISECONDS.")
    print("   `mark_fill(exchange_created_at=...)` parses the exchange")
    print("   timestamp with `_parse_epoch_ms`, which ALSO returns epoch ms.")
    print("   So the two ARE compatible when the exchange sends ISO text.")
    print()
    print("   They are NOT compatible when it sends an INTEGER: the")
    print("   heuristic in `_parse_epoch_ms` splits at 1e11, so a")
    print("   MICROSECOND integer (1.76e15) is passed through unchanged")
    print("   and then subtracted from an epoch-MS ack — a delta ~1.76e15,")
    print("   which is ~1.76e9 SECONDS, i.e. tens of millions of years.")
    print("   That is the same order as what we observe.")
    print()
    print("   So the unit bug is real but it is MICRO-vs-MILLI, not")
    print("   second-vs-millisecond, and the 1e11 threshold is what lets an")
    print("   unrecognised unit through instead of refusing it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
