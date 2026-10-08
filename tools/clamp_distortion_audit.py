"""Does the fee-wall clamp destroy the strategy's edge?

The clamp forces every stop UP to the fee-wall floor (0.48% of price,
or 0.24% under the Scalper Offer). 88.9% of recorded setups are bound
by it. Because the target is an R-multiple of the stop, a stop padded
4x also pushes the target 4x further away in PRICE terms -- and a target
1.44% away on a 5m/15m bar is a different trade from one 0.32% away,
hit far less often.

This buckets the recorded corpus by the stop the STRATEGY asked for and
reports what those setups actually went on to do. If the thesis holds,
narrow natural stops should show a materially higher hit rate than the
wide ones the clamp pushes setups into.
"""

import glob
import json
import sys
from collections import defaultdict

sys.path.insert(0, ".")

CLAMP_OLD = 0.0048
CLAMP_OFFER = 0.0024

# Bucketed by the stop the strategy chose, before any clamp.
BUCKETS = [
    (0.0000, 0.0010, "< 0.10%"),
    (0.0010, 0.0020, "0.10-0.20%"),
    (0.0020, 0.0030, "0.20-0.30%"),
    (0.0030, 0.0048, "0.30-0.48%"),
    (0.0048, 0.0080, "0.48-0.80%"),
    (0.0080, 99.0, "> 0.80%"),
]


def realised_r(row):
    stop_fraction = row.get("stop_fraction") or 0.0
    if not stop_fraction:
        return None
    tp_fraction = row.get("tp_fraction") or 0.0
    target_r = tp_fraction / stop_fraction
    outcome = str(row.get("outcome") or "").lower()
    if outcome in ("target", "tp", "win"):
        return target_r
    if outcome in ("stop", "sl", "loss"):
        return -1.0
    mfe, mae = row.get("mfe_r"), row.get("mae_r")
    if mfe is None:
        return None
    if mae is not None and mae >= 1.0 and mfe < target_r:
        return -1.0
    return float(mfe)


def main():
    buckets = {label: [] for _, _, label in BUCKETS}
    total = 0
    for path in glob.glob("data/research/candidates_*.jsonl"):
        for line in open(path, encoding="utf-8"):
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            stop_fraction = row.get("stop_fraction")
            if not stop_fraction:
                continue
            stop_fraction = float(stop_fraction)
            r = realised_r(row)
            if r is None:
                continue
            total += 1
            for low, high, label in BUCKETS:
                if low <= stop_fraction < high:
                    buckets[label].append(r)
                    break

    print("What setups ACTUALLY did, bucketed by the stop they asked for")
    print("(before the fee-wall clamp pads them)\n")
    print("  %-12s %8s %7s %10s %10s %8s"
          % ("natural stop", "setups", "share", "mean R", "win %", "TP dist"))
    for _, _, label in BUCKETS:
        rs = buckets[label]
        if not rs:
            continue
        mean = sum(rs) / len(rs)
        win = sum(1 for r in rs if r > 0) / len(rs) * 100.0
        mid = {
            "< 0.10%": 0.0005, "0.10-0.20%": 0.0015,
            "0.20-0.30%": 0.0025, "0.30-0.48%": 0.0039,
            "0.48-0.80%": 0.0064, "> 0.80%": 0.0100,
        }[label]
        print("  %-12s %8d %6.1f%% %+10.3f %9.1f%% %7.3f%%"
              % (label, len(rs), len(rs) / total * 100.0, mean, win,
                 mid * 3.0 * 100))

    print("\nCLAMP DISTORTION")
    # Bounds are carried on BUCKETS, not parsed back out of the labels:
    # deriving numbers from display strings is how a report starts
    # disagreeing with itself the moment a label is reworded.
    bound_old = sum(
        len(buckets[label])
        for _, high, label in BUCKETS if high <= CLAMP_OLD
    )
    bound_new = sum(
        len(buckets[label])
        for _, high, label in BUCKETS if high <= CLAMP_OFFER
    )
    print("  setups the 0.48%% clamp binds on : %d (%.1f%%)"
          % (bound_old, bound_old / total * 100.0))
    print("  setups the 0.24%% clamp binds on : %d (%.1f%%)"
          % (bound_new, bound_new / total * 100.0))
    print("  distortion relieved             : %d setups (%.1f%%)"
          % (bound_old - bound_new,
             (bound_old - bound_new) / total * 100.0))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())