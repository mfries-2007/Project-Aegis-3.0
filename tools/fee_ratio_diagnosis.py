"""
Where did the 22.89x realised-fee ratio come from?

Two competing explanations, and the fix depends on which is true:

  H1  INR commission divided by USD notional  -- the unit trap the module
      docstring already warns about. Predicted magnitude ~86x (INR/USD).
  H2  COMMISSION COMPUTED FROM config.instruments  -- i.e. the "measurement"
      was the model multiplied by itself. Predicted magnitude 1.0 per fill,
      but a MIXED journal can average to anything.

This reads the real journal and reports what is actually in it, rather than
adopting either story on faith.

Read-only.
"""

from __future__ import annotations

import json
import sys
from collections import Counter

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from execution.realised_fees import MEASUREMENT_JOURNAL_PATH


def main():
    rows = []
    try:
        with open(MEASUREMENT_JOURNAL_PATH, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    continue
    except OSError as error:
        print("cannot read journal:", error)
        return 1

    print(f"journal: {MEASUREMENT_JOURNAL_PATH}")
    print(f"rows: {len(rows):,}\n")

    provenance = Counter(str(r.get("provenance")) for r in rows)
    print("provenance of every captured row:")
    for name, count in provenance.most_common():
        print(f"  {count:6,}  {name}")

    currencies = Counter()
    rates = []
    reasons = Counter()
    for row in rows:
        for leg in (row.get("legs") or {}).values():
            currencies[leg.get("commission_currency")] += 1
            rate = leg.get("realised_rate")
            if isinstance(rate, (int, float)):
                rates.append(float(rate))
            if leg.get("reason"):
                reasons[leg["reason"]] += 1

    print("\ncommission currency seen:")
    for name, count in currencies.most_common():
        print(f"  {count:6,}  {name}")

    print("\nrejection reasons:")
    for name, count in reasons.most_common(10):
        print(f"  {count:6,}  {name}")

    if rates:
        rates_sorted = sorted(rates)
        print(f"\nrealised_rate over {len(rates):,} legs:")
        print(f"  min  {min(rates):.8f}")
        print(f"  med  {rates_sorted[len(rates_sorted) // 2]:.8f}")
        print(f"  max  {max(rates):.8f}")
        model = 0.00059
        print(f"  max as multiple of the 0.059%/side model: {max(rates) / model:.2f}x")

        # Distribution of realised_over_modelled, and the exact rows near
        # 22.89x. Sorted so the outlier tail is visible, not averaged away.
        print("\nratio distribution (realised / 0.00059 model):")
        buckets = Counter()
        for rate in rates:
            multiple = rate / model
            if multiple < 0.5:
                buckets["<0.5x"] += 1
            elif multiple < 1.5:
                buckets["~1x  (model echoed)"] += 1
            elif multiple < 50:
                buckets["1.5x-50x"] += 1
            else:
                buckets[">50x"] += 1
        for name, count in sorted(buckets.items()):
            print(f"  {count:6,}  {name}")

        near = sorted(rates, key=lambda r: abs(r / model - 22.89))[:6]
        print("\nrates closest to 22.89x:")
        for rate in near:
            print(f"  {rate:.8f}  = {rate / model:.2f}x")

    # The actual per-leg detail for the worst offenders: a 1.0 realised_rate
    # means commission == notional, which no fee schedule produces.
    print("\nlegs with an absurd rate (>=1% per side):")
    shown = 0
    for row in rows:
        for leg_name, leg in (row.get("legs") or {}).items():
            rate = leg.get("realised_rate")
            if not isinstance(rate, (int, float)) or rate < 0.01:
                continue
            if shown >= 8:
                break
            print(f"  {row.get('symbol')} {leg_name} "
                  f"comm={leg.get('commission_total')} "
                  f"{leg.get('commission_currency')} "
                  f"notional={leg.get('notional_total_usd')} "
                  f"rate={rate:.6f} "
                  f"ratio={leg.get('realised_over_modelled')} "
                  f"fills={leg.get('fill_count')}")
            shown += 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
