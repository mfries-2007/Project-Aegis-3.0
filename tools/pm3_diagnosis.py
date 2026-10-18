"""Diagnostic: is PM-3's 100%-vs-58% a feature problem or a derivation bug?

Run: python -m tools.pm3_diagnosis
"""
from __future__ import annotations

import glob
import json

import numpy as np


def load(pattern="data/research/candidates_*.jsonl"):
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
    rows = load()
    holds = np.array([float(r["bars"]) * 60.0 for r in rows])
    print(f"rows {len(holds):,}")
    for q in (10, 25, 50, 75, 90, 95, 99):
        print(f"  hold p{q:<3} {np.percentile(holds, q):8.0f} min")
    print()
    print("P(hold > T) measured:")
    for threshold in (240, 360, 480, 720, 1440):
        print(f"  T={threshold:>5} min   {float((holds > threshold).mean()):.4f}")
    print()
    median = float(np.median(holds))
    print(f"median hold        {median:.0f} min")
    print("PM-3 threshold     240 min  (TIME_RISK_MINUTES)")
    print()
    if 240.0 < median:
        print("=> THE THRESHOLD IS BELOW THE MEDIAN.")
        print("   A q90 prediction above 240 is therefore CORRECT for every row,")
        print("   and reported 'predicted_over_risk = 1.0' is arithmetic, not a")
        print("   feature failure. The model was never asked a question it")
        print("   could fail. This is a DERIVATION bug in PM-3, not a dead end.")
    else:
        print("=> threshold is above the median; the q90 test is informative and")
        print("   a 100% prediction really is a feature problem.")

    # Does session explain ANYTHING? Cheap check before adding features.
    hours = np.array([
        ((float(r.get("time") or 0) % 86400) // 3600) for r in rows
    ])
    print()
    print("median hold by entry hour (UTC) — is time-of-day informative?")
    for hour in range(0, 24, 3):
        mask = (hours >= hour) & (hours < hour + 3)
        if mask.sum() >= 50:
            print(f"  {hour:>2}-{hour + 3:>2}h  n={int(mask.sum()):>6}  "
                  f"median {np.median(holds[mask]):7.0f} min  "
                  f"P>240 {float((holds[mask] > 240).mean()):.3f}")


if __name__ == "__main__":
    main()
