"""Derive the abstention policy from the measured coverage reports.

Reads `data/reports/condition_coverage_*.json` (B2's output) and writes
`data/reports/condition_abstention_policy.json`, which is the ONE file
`decision/condition_abstention.py` reads.

WHY AN ARTIFACT AND NOT THE REPORT DIRECTLY
-------------------------------------------
The gate runs inside the decision path, on every tick. Reading a
growing set of coverage reports there would mean the gate's behaviour
changed whenever a report was regenerated — including mid-session, and
including a regeneration that quietly dropped a condition row. A
separate artifact, written by a tool that prints what it wrote, makes
the gate's input explicit and reviewable, and makes the moment it
changed a commit rather than an mtime.

FILLING GAPS
------------
A (symbol, condition) pair with no row in the report is recorded as
`tested: false` with `bars: 0`. Absence of evidence is treated as
evidence of absence here, and in the only safe direction: the gate
abstains. The reverse mistake — assuming a missing row means a
condition was fine — is the one that would have put a live order into
a market nothing had measured.

Usage:

    python -X utf8 -m tools.build_abstention_policy            # all reports
    python -X utf8 -m tools.build_abstention_policy --dry-run  # print only

Exit code 0 on a written policy, 1 when no coverage report could be
read (nothing is written then — a policy built from nothing would be a
gate that abstains forever, or worse, one built from an empty file).
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.paths import DATA_DIR  # noqa: E402
from decision.condition_abstention import (  # noqa: E402
    ABSTENTION_POLICY_PATH,
    CONDITIONS,
    MIN_BARS_PER_CONDITION,
)

COVERAGE_DIR = DATA_DIR / "reports"


def _reports(directory):
    """Every condition_coverage_*.json, newest last by filename date."""
    return sorted(
        p for p in directory.glob("condition_coverage_*.json")
        if p.is_file()
    )


def build(directory=None):
    """Merge every coverage report into one per-symbol policy table."""
    directory = directory or COVERAGE_DIR
    paths = _reports(directory)
    if not paths:
        return None, []

    cells = {}
    sources = []
    for path in paths:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            print(f"  [skip] {path.name}: {error}")
            continue
        sources.append(path.name)
        for symbol, entry in (payload.get("symbols") or {}).items():
            sym = str(symbol).strip().upper()
            # Union across reports, never overwrite. Files are named by
            # date AND resolution (condition_coverage_1h_2026-10-19 vs
            # condition_coverage_1m_2026-10-19): same-date reports are
            # different samplings of the same tape, and later-wins let
            # the 1m file erase BTCUSD's measured A5 (1,615 VOLATILE
            # bars at 1h) - understating coverage and abstaining where
            # evidence exists. A (symbol, condition) pair is TESTED if
            # ANY source measured it; bars keeps the MAX across sources
            # (strongest single-source evidence - never a sum, windows
            # overlap). Absence from every report stays untested.
            table = cells.setdefault(sym, {})
            conditions = entry.get("conditions") or {}
            for name in CONDITIONS:
                row = conditions.get(name) or {}
                try:
                    bars = int(row.get("bars") or 0)
                except (TypeError, ValueError):
                    bars = 0
                row_tested = bool(
                    row.get("tested")
                    if "tested" in row
                    else bars >= MIN_BARS_PER_CONDITION
                )
                prior = table.get(name)
                if prior is None:
                    table[name] = {
                        "bars": bars,
                        "tested": row_tested,
                        "share": row.get("share"),
                    }
                else:
                    if bars > prior["bars"]:
                        prior["bars"] = bars
                        prior["share"] = row.get("share")
                    prior["tested"] = prior["tested"] or row_tested
    return {"cells": cells}, sources


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--directory", default=None)
    args = parser.parse_args(argv)

    policy, sources = build(args.directory)
    if not policy:
        print("NO COVERAGE REPORT FOUND — nothing written.")
        print(f"  looked in: {args.directory or COVERAGE_DIR}")
        return 1

    print(f"sources: {', '.join(sources)}")
    print(f"min bars per condition: {MIN_BARS_PER_CONDITION}")
    print()

    untested_total = 0
    for symbol in sorted(policy["cells"]):
        table = policy["cells"][symbol]
        untested = [n for n in CONDITIONS if not table[n]["tested"]]
        untested_total += len(untested)
        print(f"  {symbol}")
        for name in CONDITIONS:
            row = table[name]
            flag = "tested" if row["tested"] else "UNTESTED"
            print(f"    {name:18s} {row['bars']:>6d} bars  {flag}")
        print(f"    => abstains in: {', '.join(untested) or 'nothing'}")
        print()

    print(f"symbols: {len(policy['cells'])}, "
          f"untested (symbol, condition) pairs: {untested_total}")

    if args.dry_run:
        print("DRY RUN — nothing written.")
        return 0

    payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "min_bars_per_condition": MIN_BARS_PER_CONDITION,
        "conditions": list(CONDITIONS),
        "sources": sources,
        **policy,
    }
    ABSTENTION_POLICY_PATH.parent.mkdir(parents=True, exist_ok=True)
    ABSTENTION_POLICY_PATH.write_text(
        json.dumps(payload, indent=2, sort_keys=True), encoding="utf-8"
    )
    print(f"\nwritten: {ABSTENTION_POLICY_PATH}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
