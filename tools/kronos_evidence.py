"""Kronos Stage-0 evidence table (docs/KRONOS_REVIEW.md Stage 0).

Reads the NEWEST oracle_<SYMBOL>_<stamp>.json per symbol under
data/kronos_oracle/ and prints the pre-registered evidence:

1. CALIBRATION — % of eval points whose realized close sat inside the
   empirical P10-P90 envelope at mid-horizon and horizon-end.
   Pre-registered gate: >= 60% containment, n >= 30.
2. DIRECTIONAL ACCURACY — median-path direction vs realized direction.
   Useful only above ~52% at these sample sizes.
3. BAND WIDTH — median envelope width at horizon-end as % of price.
   A trivially-wide band can hit the containment gate with zero usable
   signal; the width column is what keeps the verdict honest.

Net-improvement replay (P(forecast)-weighted confidence vs round-4 ETH
net) is deliberately NOT faked here: the 30 eval points sit ~72 hours
apart across the archive, so nearest-point matching to trade entries
would be noise. It requires a dedicated oracle run aligned to trade
timestamps — Stage 0b, only if calibration passes.

Usage:
    .venv/Scripts/python.exe -m tools.kronos_evidence [--symbol ETHUSD BTCUSD]
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from core.paths import DATA_DIR

OUT_DIR = DATA_DIR / "kronos_oracle"

CONTAINMENT_GATE = 70.0
MIN_SAMPLE = 50


def newest_output(symbol: str) -> Path | None:
    candidates = sorted(OUT_DIR.glob(f"oracle_{symbol}_*.json"))
    return candidates[-1] if candidates else None


def _fmt(value: float | None, suffix: str = "") -> str:
    return "n/a" if value is None else f"{value}{suffix}"


def symbol_table(symbol: str) -> list[str]:
    path = newest_output(symbol)
    lines: list[str] = []
    if path is None:
        lines.append(f"{symbol}: no oracle output found")
        return lines

    data = json.loads(path.read_text(encoding="utf-8"))
    n = data.get("eval_points_ok", 0)
    cal_mid = data.get("calibration_mid")
    cal_end = data.get("calibration_end")
    dirn = data.get("directional_accuracy")
    width = data.get("median_band_width_pct")
    secs = data.get("median_seconds_per_point")
    wall = data.get("wall_seconds")

    lines.append(f"{symbol}  ({path.name})")
    lines.append(
        f"  eval points OK: {n}"
        f"  (requested {data.get('eval_points_requested', '?')},"
        f" horizon {data.get('horizon')}m, lookback {data.get('lookback')},"
        f" {data.get('sample_count')} paths/point)"
    )
    lines.append(
        f"  calibration  mid-horizon: {_fmt(cal_mid, '%')}   "
        f"horizon-end: {_fmt(cal_end, '%')}   (gate >= {CONTAINMENT_GATE:.0f}%)"
    )
    lines.append(
        f"  directional accuracy: {_fmt(dirn, '%')}"
        f"   (coin-flip 50%; useful > 52% at this n)"
    )
    lines.append(
        f"  median envelope width @ horizon end: {_fmt(width, '% of price')}"
        f"   median cost/point: {_fmt(secs, 's')}   wall: {_fmt(wall, 's')}"
    )

    # Verdict — pre-registered.
    if n == 0:
        lines.append("  VERDICT: no successful eval points — nothing to verdict.")
        return lines
    containment = cal_mid if cal_mid is not None else cal_end
    if containment is None:
        lines.append("  VERDICT: malformed output (no calibration fields).")
        return lines
    cal_pass = containment >= CONTAINMENT_GATE
    sample_ok = n >= MIN_SAMPLE
    if cal_pass and sample_ok:
        lines.append(
            f"  VERDICT: calibration PASS ({containment}% >= {CONTAINMENT_GATE:.0f}%,"
            f" n={n}) — Stage 0b (trade-timestamp replay) is now justified."
        )
    elif cal_pass:
        lines.append(
            f"  VERDICT: calibration PASSES on this sample ({containment}%) but"
            f" n={n} < {MIN_SAMPLE} — pilot evidence only; extend eval points"
            f" before promoting."
        )
    else:
        lines.append(
            f"  VERDICT: calibration FAIL ({containment}% < {CONTAINMENT_GATE:.0f}%)."
            f" The envelope does not track realized price — per the pre-registered"
            f" rule the idea dies cleanly unless fine-tuning (Stage 1) is worth"
            f" one attempt on its own evidence."
        )
    if width is not None and cal_pass and width > 5.0:
        lines.append(
            f"  CAVEAT: median width {width}% of price — containment may reflect"
            f" band width, not skill. Compare against the ATR-band baseline"
            f" before promoting."
        )
    return lines


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--symbol",
        nargs="+",
        default=["ETHUSD", "BTCUSD"],
        help="symbols to aggregate (default: ETHUSD BTCUSD)",
    )
    args = parser.parse_args(argv)

    print("Kronos Stage-0 evidence (docs/KRONOS_REVIEW.md, pre-registered gates)")
    print("=" * 72)
    any_found = False
    for symbol in args.symbol:
        lines = symbol_table(symbol)
        any_found = any_found or ("no oracle output" not in lines[0])
        print("\n".join(lines))
        print("-" * 72)
    if not any_found:
        print("No oracle outputs yet — run tools.kronos_oracle first.")
        return 1
    print(
        "Net-improvement replay is Stage 0b: needs oracle forecasts AT trade"
        "\nentry timestamps (30 archive-spaced points cannot stand in)."
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
