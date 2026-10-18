"""
Which symbol should the maker-entry experiment target?

The operator asked for "another symbol where volume is high and we can
easily trade and volume flow too much". That is a real question and it has a
measurable answer in the research corpus — but ONLY for symbols that have a
corpus. XRPUSD's swing file is ZERO BYTES, so no volume claim about XRPUSD
can be made from this repo at all.

What this measures, per symbol/mode:
  * candidates captured (opportunity volume)
  * median stop fraction — the fee-wall driver, since toll = round_trip/stop
  * implied fee toll in R, i.e. how much of the risk the fee consumes
  * whether ANY maker work is possible: a maker entry needs trades that
    resolve, and it needs a touch probability worth waiting for

Read-only.
"""

from __future__ import annotations

import glob
import json
import math
import statistics
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

TAKER = 0.00059          # list tier incl. GST — ASSUMED, see note below
ROUND_TRIP = TAKER * 2


def main():
    files = sorted(glob.glob("data/research/candidates_*.jsonl"))
    if not files:
        print("no corpus files")
        return 1

    print("=" * 78)
    print("SYMBOL SELECTION FOR THE MAKER-ENTRY EXPERIMENT")
    print("=" * 78)
    print(f"fee assumption: {TAKER*100:.3f}%/side taker, "
          f"{ROUND_TRIP*100:.3f}% round trip")
    print("NOTE: this is the LIST tier, NOT a measured tier. Every 'toll'")
    print("      below is therefore an estimate on an assumed cost.\n")

    rows_out = []
    for path in files:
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
            continue

        name = path.replace("data/research/candidates_", "") \
                    .replace(".jsonl", "")
        if not rows:
            rows_out.append((name, 0, None, None, None, 0.0, 0.0, 0.0))
            print(f"{name:26s} NO DATA (file is empty)")
            continue

        stops = []
        wins = 0
        resolved = 0
        for row in rows:
            try:
                stop = float(row.get("stop_fraction") or 0.0)
            except (TypeError, ValueError):
                continue
            if stop > 0 and math.isfinite(stop):
                stops.append(stop)
            outcome = row.get("outcome")
            if outcome in ("target", "stop"):
                resolved += 1
                if outcome == "target":
                    wins += 1

        if not stops:
            print(f"{name:26s} no usable stop_fraction")
            continue

        stops.sort()
        median_stop = statistics.median(stops)
        p25 = stops[int(len(stops) * 0.25)]
        toll = ROUND_TRIP / median_stop
        wr = (wins / resolved) if resolved else 0.0
        rows_out.append((
            name, len(rows), median_stop, p25, toll, wr, resolved,
            toll * (1 - wr) - wr if resolved else 0.0,
        ))

    print(f"\n{'symbol/mode':26s} {'n':>7s} {'med stop':>10s} "
          f"{'fee toll':>10s} {'WR':>7s} {'resolved':>9s}")
    print("-" * 78)
    for entry in sorted(rows_out, key=lambda r: (r[4] is None, r[4] or 0)):
        (name, n, med, p25, toll, wr, resolved, net) = entry
        if med is None:
            continue
        print(f"{name:26s} {n:7,} {med*100:9.4f}% {toll:9.2f}R "
              f"{wr*100:6.1f}% {resolved:9,}")

    print("\nREAD THIS:")
    print("  * fee toll = round_trip / median stop. It is quantity-")
    print("    independent, so it is a property of GEOMETRY, not size.")
    print("  * The maker lever targets exactly this number: converting one")
    print("    leg from taker to maker cuts it by roughly the fee delta.")
    print("  * A symbol with a LOW toll has little to gain from maker; a")
    print("    symbol with a HIGH toll is where the maker fee matters most,")
    print("    but also where the strategy is furthest from viable.")
    print("  * XRPUSD has NO corpus. Its volume cannot be assessed from")
    print("    this repo, and the maker experiment cannot be measured on it")
    print("    until a scan produces one.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
