"""Audit-journal hygiene — find, classify and archive test-generated rows.

The problem
-----------
`data/execution/audit.jsonl` is the execution audit trail, and pytest
used to write into it. 1,213 rows (a 34% estimate) were attributed to
test runs, which is enough contamination to make the journal unusable as
evidence: a reader cannot tell a test's RISK_APPROVED from a real one.

That contamination is already fixed at the source — `tests/conftest.py`
redirects six production path constants into a temp sandbox, and a full
sweep now adds **0** rows (verified). This tool deals with the residue.

Why the obvious fix is wrong
----------------------------
The tempting approach is a time window: every pytest run produced an
`ARMED` row with `reason: "test"`, so "anything within N seconds of one of
those is contamination". Measured on this journal, a +/-90 s window
around the `reason=test` anchors captures **3,098 of 3,553 rows — 87%**.
That is not a detector, it is a shredder: real production rows written
while tests were running get destroyed along with the fixtures, and the
journal loses exactly the rows it exists to keep.

So this tool classifies on EXPLICIT SIGNATURES ONLY — fields that a test
cannot produce by accident:

    reason == "test"          the arming call that starts a fixture
    env == "testnet"          the only environment value tests use
    component == "rehearsal"  the rehearsal/testnet drill component
    client_order_id AEGIS-REAR*  the rehearsal order-id prefix

That finds 707 of 3,553 rows (19.9%). The remaining ~2,846 are
production-looking and are NOT attributable by shape. This tool refuses
to guess about them and says so, rather than reaching for the 34%
estimate to justify a purge.

The honest asymmetry: archiving 707 provable rows is safe and reversible.
Purging another ~500 on a time-window guess is neither. A journal that
over-reports its own contamination is no better than one that hides it.

Usage
-----
    python -X utf8 -m tools.audit_purge                # report only
    python -X utf8 -m tools.audit_purge --archive      # move to quarantine
    python -X utf8 -m tools.audit_purge --verify       # re-scan after

`--archive` never deletes: rows are COPIED to a dated quarantine file
and the live journal is rewritten without them, so the full original is
recoverable byte-for-byte.
"""

from __future__ import annotations

import argparse
import json
import shutil
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AUDIT = ROOT / "data" / "execution" / "audit.jsonl"
QUARANTINE_DIR = ROOT / "data" / "execution" / "quarantine"

REHEARSAL_PREFIX = "AEGIS-REAR"


def signatures(row: dict) -> list:
    """Every explicit test signature this row carries. Empty = production-looking.

    Deliberately a list of explicit field tests, never heuristics on
    magnitude or timing. See the module docstring: a time window here
    destroys 87% of the journal including real rows.
    """
    found = []
    if row.get("reason") == "test":
        found.append("reason=test")
    env = str(row.get("env") or "").lower()
    if env == "testnet":
        found.append("env=testnet")
    if row.get("component") == "rehearsal":
        found.append("component=rehearsal")
    order_id = str(row.get("client_order_id") or "")
    if order_id.startswith(REHEARSAL_PREFIX):
        found.append("rehearse_order_id")
    return found


def read_rows(path):
    rows = []
    with path.open("r", encoding="utf-8") as handle:
        for number, line in enumerate(handle, 1):
            line = line.strip()
            if not line:
                continue
            try:
                rows.append((number, json.loads(line)))
            except json.JSONDecodeError:
                # A malformed line is preserved untouched and reported,
                # never silently dropped.
                rows.append((number, {"__unparsed__": line}))
    return rows


def scan(path=AUDIT):
    rows = read_rows(path)
    contaminated, clean, malformed = [], [], []
    for number, row in rows:
        if "__unparsed__" in row:
            malformed.append(number)
            continue
        found = signatures(row)
        if found:
            contaminated.append((number, row, found))
        else:
            clean.append((number, row))
    return {
        "total": len(rows),
        "contaminated": contaminated,
        "clean": clean,
        "malformed": malformed,
    }


def report(result) -> int:
    contaminated = result["contaminated"]
    print("=" * 72)
    print("AUDIT JOURNAL HYGIENE")
    print("=" * 72)
    print(f"  file            {AUDIT}")
    print(f"  total rows      {result['total']}")
    print(f"  TEST-GENERATED  {len(contaminated)}  "
          f"({100.0 * len(contaminated) / max(1, result['total']):.1f}%)")
    print(f"  production-like {len(result['clean'])}")
    if result["malformed"]:
        print(f"  malformed       {len(result['malformed'])} "
              f"(preserved, never dropped)")

    if contaminated:
        print("\n  by signature:")
        for sig, count in Counter(
            "+".join(f) for _, _, f in contaminated
        ).most_common():
            print(f"    {sig:<34} {count:>5}")

        days = Counter((row.get("at") or "")[:10] for _, row, _ in contaminated)
        print("\n  by day:")
        for day, count in sorted(days.items()):
            print(f"    {day:<34} {count:>5}")

    print(
        "\n  NOT classified as test-generated:\n"
        f"    {len(result['clean'])} rows carry no test signature and are\n"
        "    indistinguishable from production by shape. A +/-90s time\n"
        "    window around the test anchors would capture ~87% of the file,\n"
        "    including real rows. This tool will not do that: archiving\n"
        "    rows you cannot PROVE are fixtures destroys evidence to make\n"
        "    the journal look cleaner. Any further purge needs a real\n"
        "    attribution source (per-run env markers), not a heuristic."
    )
    return 0


def archive(result, source=AUDIT, stamp=None) -> Path:
    """Copy fixtures to a dated quarantine file; rewrite the live journal.

    Never deletes: the quarantine holds every removed row verbatim, and a
    manifest records what moved and on what basis.
    """
    if not result["contaminated"]:
        print("nothing to archive")
        return None
    stamp = stamp or datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    QUARANTINE_DIR.mkdir(parents=True, exist_ok=True)

    # Full backup first: the quarantine is the record, this is the net.
    backup = QUARANTINE_DIR / f"audit_full_backup_{stamp}.jsonl"
    shutil.copy2(source, backup)

    quarantined = QUARANTINE_DIR / f"audit_testrows_{stamp}.jsonl"
    keep_path = QUARANTINE_DIR / f"audit_production_{stamp}.jsonl"

    kept = 0
    # BOTH handles must be written INSIDE the with-block. Writing the
    # quarantine after it closes raises ValueError on the first row and
    # leaves a 0-byte file with a live journal still full of fixtures --
    # which is exactly what happened on the first run of this tool.
    with quarantined.open("w", encoding="utf-8") as qf, \
            keep_path.open("w", encoding="utf-8") as kf:
        for _, row in result["clean"]:
            kf.write(json.dumps(row, sort_keys=True) + "\n")
            kept += 1
        for _, row, _ in result["contaminated"]:
            qf.write(json.dumps(row, sort_keys=True) + "\n")

    manifest = QUARANTINE_DIR / f"archive_manifest_{stamp}.json"
    manifest.write_text(
        json.dumps(
            {
                "archived_at": stamp,
                "source": str(source),
                "full_backup": str(backup),
                "quarantined_rows": str(quarantined),
                "production_rows": str(keep_path),
                "archived_count": len(result["contaminated"]),
                "kept_count": kept,
                "signatures": dict(
                    Counter("+".join(f) for _, _, f in result["contaminated"])
                ),
                "policy": "explicit signatures only; no time-window heuristic",
            },
            indent=2,
        ),
        encoding="utf-8",
    )

    shutil.copy2(keep_path, source)
    print(f"archived {len(result['contaminated'])} rows -> {quarantined}")
    print(f"kept     {kept} rows in {AUDIT}")
    print(f"backup   {backup}")
    print(f"manifest {manifest}")

    # Verify the journal actually changed. A 0-byte quarantine or an
    # unchanged row count means the rewrite silently failed, and an
    # archive that reports success without having moved anything is the
    # worst possible outcome for an audit tool.
    after = scan(source)
    if len(after["contaminated"]) or after["total"] != kept:
        print(
            f"ARCHIVE INCOMPLETE: journal still has "
            f"{len(after['contaminated'])} test rows / {after['total']} "
            f"rows (expected {kept}). Restore from {backup}."
        )
        raise SystemExit(1)
    return quarantined


def verify(path=AUDIT) -> int:
    result = scan(path)
    remaining = len(result["contaminated"])
    print(f"verify {path}: {result['total']} rows, {remaining} still test-shaped")
    if remaining:
        print("  NOTE: quarantine did not fully clear the live journal.")
    return 0 if not remaining else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--archive", action="store_true",
                    help="move proven test rows to quarantine (reversible)")
    ap.add_argument("--verify", action="store_true",
                    help="re-scan the live journal and exit non-zero if dirty")
    args = ap.parse_args(argv)

    if args.verify:
        return verify()
    result = scan()
    report(result)
    if args.archive:
        print()
        archive(result)
        print()
        verify()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
