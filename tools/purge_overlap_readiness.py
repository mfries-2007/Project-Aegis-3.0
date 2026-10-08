"""Purge-overlaps readiness — is the corpus able to answer, yet?

    python -X utf8 -m tools.purge_overlap_readiness
    python -X utf8 -m tools.purge_overlap_readiness --json

WHY THIS EXISTS
---------------
`expanding_time_folds` ships `purge_overlaps=False` for one reason,
measured in b7ef3e5: the learning corpus could not answer whether
consecutive trades' holding periods overlap, because every record's only
close stamp was actually an OPEN stamp (TradeDatabase.save() stamped
`timestamp` at INSERT). The root cause is fixed -- open_trade and
close_trade now stamp real edges, and build_record carries them -- but
the fix only helps records born AFTER it. This tool measures the wait:
how many span-bearing records exist, how many the overlap check needs,
and (at the observed ingest rate) how far away that is.

The number that matters is NOT the corpus size. It is the count of
records with a real (opened_at, closed_at) pair -- everything else is
legacy weight that the overlap question cannot read.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.stdout.reconfigure(encoding="utf-8", errors="replace")

from core.paths import DATA_DIR

# The smallest sample the repo's own gates treat as a verdict (walk-
# forward per-fold floor is 30; bootstrap MIN_TRADES is 20; the overlap
# question is asked per consecutive pair, so 50 records gives ~49 pairs
# -- the first size where a rate has error bars).
MIN_SPAN_RECORDS = 50

TRADES_DIR = DATA_DIR / "learning" / "trades"


def audit(trades_dir: Path = TRADES_DIR, min_span_records: int = MIN_SPAN_RECORDS):
    records = []
    if trades_dir.exists():
        for path in sorted(trades_dir.rglob("*.json")):
            try:
                records.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue

    with_span = [
        r for r in records
        if r.get("opened_at") and r.get("closed_at")
    ]
    closed_only = [r for r in records if not (r.get("opened_at") and r.get("closed_at")) and r.get("closed_at")]
    no_close = [r for r in records if not r.get("closed_at")]

    # Ingest rate: closes-per-day over the legacy corpus gives the only
    # rate the tree has actually produced.
    days = Counter()
    for r in records:
        closed = r.get("closed_at") or ""
        if len(closed) >= 10:
            days[closed[:10]] += 1
    active_days = len(days)
    per_day = (len(records) / active_days) if active_days else 0.0
    missing = max(0, min_span_records - len(with_span))
    days_needed = (missing / per_day) if (missing and per_day) else (0 if not missing else None)

    decidable = len(with_span) >= min_span_records
    return {
        "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "records": len(records),
        "with_hold_span": len(with_span),
        "closed_only_legacy": len(closed_only),
        "no_close_stamp": len(no_close),
        "min_span_records": min_span_records,
        "verdict": "DECIDABLE" if decidable else "UNDECIDABLE",
        "records_remaining": missing,
        "observed_closes_per_day": round(per_day, 2),
        "observed_active_days": active_days,
        "projected_days_to_decidable": (
            None if days_needed is None else round(days_needed, 1)
        ),
        "note": (
            "spans only accrue on records born after the 2d98639 fix "
            "(open_trade/close_trade stamps); the running app must be "
            "restarted for new records to carry them"
            if not decidable
            else "the overlap question can now be asked on real spans"
        ),
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--min-records", type=int, default=MIN_SPAN_RECORDS)
    args = parser.parse_args(argv)

    report = audit(min_span_records=args.min_records)
    if args.json:
        print(json.dumps(report, indent=2))
        return 0

    print("PURGE-OVERLAPS READINESS")
    print(f"  corpus records          : {report['records']}")
    print(f"  with real hold span     : {report['with_hold_span']}")
    print(f"  closed-only (legacy)    : {report['closed_only_legacy']}")
    print(f"  no close stamp          : {report['no_close_stamp']}")
    print(f"  needed for a verdict    : {report['min_span_records']}")
    print(f"  remaining               : {report['records_remaining']}")
    print(f"  observed closes/day     : {report['observed_closes_per_day']} "
          f"(over {report['observed_active_days']} active days)")
    projected = report["projected_days_to_decidable"]
    print(f"  projected days to go    : "
          f"{'~' + str(projected) if projected is not None else 'no rate observable'}")
    print(f"  VERDICT                 : {report['verdict']} -- {report['note']}")
    return 0 if report["verdict"] == "DECIDABLE" else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
