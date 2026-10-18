"""P0.2 — prove every stored backtest number says which code produced it.

The problem
-----------
`core/code_fingerprint.py` stamps `code_fingerprint` into every export
written from 2026-10-02 onward. Exports written BEFORE that existed carry
no such block, and their numbers sit in the same folders as current ones,
under the same `*_latest.json` name. Round 8 (BTCUSD SWING, 42 trades,
PF 1.1083) is exactly this: it launched at 19:57:38 and its export has
`fingerprint: None`. Its legs ran as separate processes while edits landed
mid-round, so leg-to-leg comparison inside it is invalid.

A number nobody can attribute to a code version is not evidence. This
tool finds those and says so, rather than leaving the reader to assume
the newest file is the newest code.

What it reports
---------------
  comparable    every export in the set shares one source_hash
  stale-baseline  same commit, different source_hash (edited tree)
  different-commit  different commits — comparable only within a commit
  unattributed  NO fingerprint block at all — baseline UNKNOWN

and, independently of the code, WHICH INPUT the export read:

  same-data          every attributed export read the same candle set
  different-data     the candle_hash differs — the money moved with the data
                     file, not with the code (the 2026-10-13 XRP 30d re-run
                     moved every figure, +12.6% expectancy, code unchanged)
  unattributed-data  no dataset_manifest, so the input is UNKNOWN

Usage
-----
    python -X utf8 -m tools.baseline_audit                    # all exports
    python -X utf8 -m tools.baseline_audit --dir "data/backtests/output"
    python -X utf8 -m tools.baseline_audit --strict           # exit 1 if any
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

from backtesting.dataset_manifest import compare_datasets, dataset_identity
from core.code_fingerprint import compare_fingerprints

ROOT = Path(__file__).resolve().parent.parent


def _exports_under(root: Path):
    """Every export-shaped json under root, skipping progress heartbeats."""
    if not root.exists():
        return
    for path in sorted(root.rglob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        # Progress heartbeats carry status/analyzed, exports carry summary.
        if "summary" in data or "code_fingerprint" in data:
            yield path, data


def _label(data: dict) -> str:
    symbol = data.get("symbol") or "?"
    mode = data.get("mode") or "?"
    return f"{symbol} {mode}"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--dir",
        default="data/backtests/output",
        help="directory to scan (default: the round output tree)",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help=(
            "exit 1 when any export is unattributed, the code set is "
            "mixed, or the candle sets differ"
        ),
    )
    args = parser.parse_args()

    root = ROOT / args.dir if not Path(args.dir).is_absolute() else Path(args.dir)

    rows = []
    for path, data in _exports_under(root):
        rows.append((path, data))

    if not rows:
        print(f"no exports found under {root}")
        return 0

    print("=" * 74)
    print("BASELINE AUDIT — is every stored number attributable to code?")
    print("=" * 74)
    print(f"  scanning {root}")
    print(f"  {len(rows)} export(s)\n")

    attributed = []
    unattributed = []
    for path, data in rows:
        fp = data.get("code_fingerprint")
        if not fp or not fp.get("source_hash"):
            unattributed.append((path, data))
        else:
            attributed.append((path, data))

    # Comparability is only meaningful among attributed exports.
    verdicts = Counter()
    if attributed:
        reference = attributed[0][1]["code_fingerprint"]
        for _, data in attributed:
            verdicts[
                compare_fingerprints(reference, data["code_fingerprint"])
            ] += 1

    # The other half of attribution: WHICH INPUT. Two exports can share a
    # source_hash and still be different experiments, and without this the
    # money move between them gets blamed on the code.
    dataset_reference = (
        dataset_identity(attributed[0][1]) if attributed else None
    )
    dataset_verdicts = Counter()
    for _, data in attributed:
        dataset_verdicts[
            compare_datasets(dataset_reference, dataset_identity(data))
        ] += 1

    print("ATTRIBUTED (carry a source_hash)")
    for path, data in attributed:
        fp = data["code_fingerprint"]
        print(f"  {fp.get('fingerprint'):32s} {_label(data):16s} "
              f"{path.parent.name}")
    if not attributed:
        print("  (none)")
    print()

    print("UNATTRIBUTED — baseline UNKNOWN, do not use for a verdict")
    for path, data in unattributed:
        summary = data.get("summary") or {}
        trades = summary.get("total_trades")
        pf = summary.get("profit_factor")
        print(f"  {_label(data):16s} trades={trades} pf={pf}")
        print(f"      {path}")
    if not unattributed:
        print("  (none)")
    print()

    if attributed:
        print("COMPARABILITY across attributed exports")
        for verdict, n in verdicts.most_common():
            print(f"  {verdict:18s} {n}")
        print()

        print("DATASET IDENTITY across attributed exports")
        for path, data in attributed:
            identity = dataset_identity(data) or {}
            candle = (identity.get("candle_hash") or "unrecorded")[:12]
            count = identity.get("candle_count")
            print(f"  {candle:12s} n={str(count):>7s} "
                  f"{_label(data):16s} {path.parent.name}")
        print()
        for verdict, n in dataset_verdicts.most_common():
            print(f"  {verdict:18s} {n}")
        print()

    mixed = len({d["code_fingerprint"].get("source_hash") for _, d in attributed}) > 1
    # A dataset disagreement is fatal on its own: two exports can share a
    # source_hash and still be different experiments.
    mixed_data = dataset_verdicts.get("different-data", 0) > 0
    unknown_data = dataset_verdicts.get("unattributed-data", 0) > 0
    bad = (
        bool(unattributed)
        or mixed
        or "stale-baseline" in verdicts
        or mixed_data
        or unknown_data
    )

    if unattributed:
        print(f"VERDICT: {len(unattributed)} export(s) CANNOT be attributed to a "
              "code version.")
        print("         Those numbers are unusable as evidence until a clean "
              "re-run on one frozen commit replaces them.")
    if mixed:
        print("VERDICT: attributed exports span MORE THAN ONE source_hash.")
        print("         They were produced by different code and must not be "
              "compared to each other.")
    if mixed_data:
        print("VERDICT: attributed exports read DIFFERENT CANDLE SETS.")
        print("         Same code over different data is a different "
              "experiment: any money move between them belongs to the data "
              "file, not the code. Re-run the legs against one archive "
              "before comparing cells.")
    if unknown_data:
        print(f"VERDICT: {dataset_verdicts['unattributed-data']} export(s) "
              "carry no dataset_manifest, so the input they read is UNKNOWN.")
    if not bad:
        print("VERDICT: every export is attributed and the set is consistent.")

    return 1 if (args.strict and bad) else 0


if __name__ == "__main__":
    raise SystemExit(main())
