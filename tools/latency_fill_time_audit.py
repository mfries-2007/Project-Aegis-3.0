"""Is the fill timestamp stale, or constant, or unit-wrong?

Three hypotheses remain after ruling out seconds/ms and timezone by
magnitude. This separates them using the ONE thing the journal lets us
cross-check: `at` (when the record was written) versus the fill timestamp
implied by `at - ack_to_fill_ms`.

  H1 CONSTANT  every record implies the same fill instant -> a fixed
               value is being read, not a per-fill timestamp
  H2 STALE     implied instant varies but sits well BEFORE `at`, and
               clusters in a short window -> an old batch is being matched
  H3 UNIT      implied instant varies in proportion to `at` -> a scale error

Read-only.
"""

from __future__ import annotations

import datetime as dt
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PATH = "data/execution/demo_latency.jsonl"


def main():
    rows = []
    with open(PATH, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                rows.append(json.loads(line))

    bad = [
        r for r in rows
        if isinstance(r.get("latency_ms"), dict)
        and r["latency_ms"].get("ack_to_fill_ms") is not None
        and r["latency_ms"]["ack_to_fill_ms"] < 0
    ]
    if not bad:
        print("no negative records")
        return 1

    pairs = []
    for record in bad:
        at_ms = dt.datetime.fromisoformat(record["at"]).timestamp() * 1000.0
        implied = at_ms + record["latency_ms"]["ack_to_fill_ms"]
        pairs.append((at_ms, implied, record))

    ats = [p[0] for p in pairs]
    implieds = [p[1] for p in pairs]

    def iso(ms):
        return dt.datetime.fromtimestamp(
            ms / 1000.0, dt.timezone.utc
        ).isoformat(timespec="seconds")

    print("=" * 72)
    print(f"NEGATIVE ack_to_fill_ms — {len(bad)} records")
    print("=" * 72)
    print(f"  record 'at'   spans {((max(ats)-min(ats))/1000.0)/86400:.2f} days"
          f"   {iso(min(ats))} -> {iso(max(ats))}")
    print(f"  implied fill  spans {((max(implieds)-min(implieds))/1000.0):.1f} s"
          f"   {iso(min(implieds))} -> {iso(max(implieds))}")
    print()

    implied_spread = max(implieds) - min(implieds)
    at_spread = max(ats) - min(ats)

    print("VERDICT")
    if implied_spread < 1000.0:
        print("  H1 CONSTANT — every record implies the SAME instant to")
        print("  within a second. A fixed value is being subtracted, so")
        print("  this is not a unit or clock error: the fill timestamp the")
        print("  recorder picked up is not this fill's timestamp at all.")
    elif implied_spread < at_spread / 10:
        print("  H2 STALE — implied instants cluster in a window far")
        print("  shorter than the record span, and sit BEFORE it. An old")
        print("  batch of fills is being matched to new orders.")
    else:
        print("  H3 UNIT — implied instants track `at` proportionally.")

    print()
    print("  implied window is "
          f"{(max(ats)-max(implieds))/1000.0/86400:.2f} days before the"
          " last record")
    print()
    print("IMPLICATION")
    print("  Whatever the cause, `ack_to_fill_ms` is currently")
    print("  UNUSABLE, and `decision_to_fill_ms` — computed from the same")
    print("  parsed value — is unusable for the same reason. Only")
    print("  `fill_time_source == 'observed_on_poll'` produces a")
    print("  trustworthy fill delta, and it contains our poll interval.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
