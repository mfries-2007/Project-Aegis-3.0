"""
What does PM-3 actually predict, and does entry time carry information?

The claim under test: "predicted-over-risk of 100% vs actual 58% means
entry-time features carry no duration information, so PM-3 is a dead end."

That number is STALE. It came from the pre-2026-10-04 metric, which asked
`q90 > T` with T = 240 min. The corpus median hold is 360 min, so every
row's p90 cleared 240 by construction and the answer was 1.0 for any model
at all — a bug in the metric, not evidence about the features.

This measures the current state on three questions:

  1. With the recalibrated threshold (480, above the median) and
     ladder-interpolated P(hold > T), how close is predicted to actual?
  2. Does the ladder actually cover its stated quantiles out of sample?
  3. Does entry TIME-OF-DAY carry duration information at all — and if
     it does not, is that the reason the gate fails, or is the gate
     failing for another reason?

Read-only.
"""

from __future__ import annotations

import sys

import numpy as np

sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def load_corpus(pattern="data/research/candidates_*.jsonl"):
    """Labelled corpus rows — same loader the diagnosis tool uses.

    Defined locally rather than imported so this runs as `python -m
    tools.pm3_recheck` regardless of how the package root is resolved.
    """
    import glob
    import json

    rows = []
    for path in glob.glob(pattern):
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("outcome") and row.get("bars"):
                    rows.append(row)
    return rows


def main():
    from learning.hold_time_quantiles import (
        QUANTILES, TIME_RISK_MINUTES, evaluate_hold_time,
    )

    rows = load_corpus()
    print(f"corpus rows: {len(rows):,}\n")

    # ---- 1. current calibration -----------------------------------
    report = evaluate_hold_time(rows)
    print("=" * 70)
    print("PM-3 AS IT NOW STANDS")
    print("=" * 70)
    print(f"  rows scored      : {report.get('rows_scored')}")
    print(f"  folds scored     : {report.get('folds_scored')}")
    print(f"  threshold        : {report.get('time_risk_minutes')} min")
    print(f"  median hold      : {report.get('median_hold_minutes')}")
    print(f"  predicted P(>T)  : {report.get('predicted_over_risk'):.4f}")
    print(f"  actual    P(>T)  : {report.get('actual_over_risk'):.4f}")
    gap = abs(
        (report.get("predicted_over_risk") or 0.0)
        - (report.get("actual_over_risk") or 0.0)
    )
    print(f"  ABSOLUTE GAP     : {gap:.4f}")
    print(f"  leakage audit    : {report.get('leakage_audit')}")

    print("\n  quantile coverage (target vs realised):")
    coverage = report.get("quantile_coverage") or {}
    for q in sorted(coverage, key=float):
        target = float(q)
        print(f"    q={target:.2f}  realised {coverage[q]:.4f}"
              f"   error {coverage[q] - target:+.4f}")

    print("\n  pinball loss per rung (minutes):")
    losses = report.get("quantile_pinball") or {}
    for q in sorted(losses, key=float):
        print(f"    q={float(q):.2f}  {losses[q]:.2f}")

    # ---- 2. is entry time-of-day informative? ---------------------
    print("\n" + "=" * 70)
    print("DOES ENTRY TIME-OF-DAY CARRY DURATION INFORMATION?")
    print("=" * 70)

    hours = np.asarray(
        [float(r.get("time") or 0.0) for r in rows], dtype="float64"
    )
    bars = np.asarray(
        [float(r.get("bars") or 0.0) for r in rows], dtype="float64"
    )
    valid = (
        np.isfinite(hours) & (hours > 0)
        & np.isfinite(bars) & (bars > 0)
    )
    hour_of_day = ((hours[valid] % 86400) // 3600).astype(int)
    holds = bars[valid] * 60.0

    print(f"\n  usable rows: {len(holds):,}")
    print("\n  median hold by entry hour (UTC):")
    print("    hour   n       median   P(>480)")
    medians = []
    for hour in range(24):
        mask = hour_of_day == hour
        if mask.sum() < 50:
            continue
        median = float(np.median(holds[mask]))
        exceed = float(np.mean(holds[mask] > TIME_RISK_MINUTES))
        medians.append((hour, median, exceed, int(mask.sum())))
        print(f"    {hour:02d}h  {int(mask.sum()):6,}  {median:8.1f}   {exceed:.4f}")

    if len(medians) >= 4:
        values = [m[1] for m in medians]
        spread = max(values) - min(values)
        print(f"\n  median hold across all hours: min {min(values):.0f}, "
              f"max {max(values):.0f}, spread {spread:.0f} min")
        print(f"  spread as a fraction of the overall median: "
              f"{spread / max(np.median(holds), 1.0):.3f}")
        # A Kruskal-style read: how much of the total variance in hold
        # time does hour-of-day explain if we just group by hour?
        overall = float(np.var(holds))
        between = float(np.var([m[1] for m in medians]))
        print(f"  variance of hour-group medians {between:.1f} vs total "
              f"{overall:.1f} -> between-group share {between / max(overall, 1e-9):.4f}")

    print("\n" + "=" * 70)
    print("VERDICT ON THE CLAIM")
    print("=" * 70)

    predicted = report.get("predicted_over_risk") or 0.0
    actual = report.get("actual_over_risk") or 0.0
    gap = abs(predicted - actual)

    # Coverage is the load-bearing evidence: a calibrated quantile model
    # covers its stated level out of sample. If coverage holds, the ladder
    # is a real distribution and the features DO carry duration
    # information, whatever the hour-of-day table shows.
    coverage = report.get("quantile_coverage") or {}
    worst = max(
        (abs(coverage[str(q)] - q) for q in QUANTILES if str(q) in coverage),
        default=1.0,
    )
    median_covered = (
        abs(coverage.get("0.5", -1) - 0.5) < 0.05 if coverage else False
    )
    upper_covered = (
        abs(coverage.get("0.9", -1) - 0.9) < 0.05 if coverage else False
    )

    print(f"\n  predicted P(>T) {predicted:.4f} vs actual {actual:.4f}"
          f"  -> gap {gap:.4f}")
    print(f"  worst coverage error across the ladder: {worst:.4f}")
    print(f"  median rung covers 50%: {median_covered}")
    print(f"  upper rung covers 90%:  {upper_covered}")
    print(f"  leakage audit clean:   "
          f"{(report.get('leakage_audit') or {}).get('clean')}")

    print("\n  READ THIS BEFORE CALLING PM-3 DEAD:")
    print("  The 100%-vs-58% figure is STALE. It came from the pre-")
    print("  2026-10-04 metric `q90 > 240`, and 240 min sat BELOW the")
    print("  corpus median hold of 360 min — so every row's p90 cleared it")
    print("  for any model whatsoever. That number cannot support the")
    print("  claim that the features carry no duration information.")
    print(f"\n  Current gap is {gap:.4f} ({(predicted - actual):+.4f} bias), "
          f"not 0.42.")
    return report


if __name__ == "__main__":
    main()
