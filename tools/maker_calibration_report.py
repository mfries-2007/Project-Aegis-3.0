"""
Maker-fill CALIBRATION audit over the real corpus.

DISTINGUISH THIS FROM tools/maker_fill_report.py
-------------------------------------------------
That tool (another agent's) measures REALISED exchange fill rate from
data/execution/maker_events.jsonl — post-only rests that actually went onto
the book and either filled or were cancelled. That is the stronger
measurement and it needs real order flow.

This tool measures something else and complementary: whether the ASSUMED
touch probability used to decide maker entries is CALIBRATED against
historical outcomes. `maker_entry.py` asks "is this worth resting?" using a
modelled probability; nothing has ever checked that model against what
happened. A fill-rate report cannot show that the model was wrong — only
that the orders it produced filled.

So: their tool says "of the rests we placed, how many filled".
This one says "of the candidates the model liked, did the model like the
right ones". Both are needed; neither substitutes for the other.

Usage:
    python -m tools.maker_calibration_report
    python -m tools.maker_calibration_report --symbol BTCUSD
"""

from __future__ import annotations

import argparse
import glob
import json
import sys

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from learning.maker_fill_audit import audit_rows


def load(pattern="data/research/candidates_*.jsonl"):
    rows = []
    for path in sorted(glob.glob(pattern)):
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
    return rows


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default=None)
    args = parser.parse_args()

    rows = load()
    if args.symbol:
        rows = [r for r in rows if r.get("symbol") == args.symbol]

    print("=" * 74)
    print("MAKER-FILL CALIBRATION AUDIT (model, not exchange)")
    print("=" * 74)
    print("measures: whether the ASSUMED touch probability tracks outcome")
    print("NOT: realised exchange fill rate (see tools/maker_fill_report.py)")
    print("sigma=0 here, so probability is a function of reward:risk")
    print("geometry alone — a pure geometry-calibration check.\n")

    if not rows:
        print("no corpus rows")
        return 1

    combos = sorted({
        (r.get("symbol"), r.get("mode")) for r in rows if r.get("symbol")
    })
    passed = 0
    checked = 0

    for symbol, mode in combos:
        subset = [
            r for r in rows
            if r.get("symbol") == symbol and r.get("mode") == mode
        ]
        report = audit_rows(subset, symbol=symbol)
        if report["n_pairs"] == 0:
            print(f"{symbol:9s} {str(mode):6s}  NO USABLE ROWS "
                  f"(skipped {report['skipped']})")
            continue

        checked += 1
        if report["verdict"]["verdict"]:
            passed += 1

        print(f"{symbol:9s} {str(mode):6s}  n={report['n_pairs']:6,}  "
              f"skipped={report['skipped']:5,}  "
              f"{'PASS' if report['verdict']['verdict'] else 'FAIL'}")
        print(f"    bin               n   assumed   realised (Wilson 95%)")
        for b in report["bins"]:
            print(f"    [{b['low']:.2f},{b['high']:.2f}) {b['n']:7,} "
                  f"{b['mean_assumed']:7.3f}   {b['realised_rate']:.3f} "
                  f"({b['realised_low']:.3f}-{b['realised_high']:.3f})")
        print(f"    -> {report['verdict']['reason']}\n")

    print("=" * 74)
    print(f"VERDICT: {passed}/{checked} symbol/mode combinations calibrated")
    if checked == 0:
        print("NO symbol had enough usable rows to audit at all.")
    elif passed == 0:
        print("NONE calibrated. The assumed probability is not informative —")
        print("do NOT tune the maker policy against it.")
    print("=" * 74)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())