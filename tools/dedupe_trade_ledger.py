"""Collapse repeat closes in the TradeLogger feed. Idempotent.

WHY
---
`data/trades/completed_trades.jsonl` held XRPUSD-BUY-79dc898b910c
twice: identical signal_id, entry, exit, quantity, leverage, fees,
pnl, pnl_per_unit, result, reason and opened_at, differing only in
closed_at (08:21:38 vs 08:37:05), the derived hold span, and regime
(RANGING vs TRENDING_BEAR). One position, journaled again 15.5 minutes
later against a re-read market.

The cause is fixed in storage/trade_logger.py: the dedupe guard was a
construction-time snapshot, so it only held within one logger instance
and could not see another process's append. This tool deals with the
rows that defect already produced.

THE RULE, AND WHY IT IS NOT THE PRICE RULE
------------------------------------------
Identity here is the signal_id, which IS the entry decision -- the same
rule the store-side reconciler uses and the same reason it refuses to
key on prices (tests/test_trades_store_dedupe.py: ids 130/131 are two
real trades that shared entry, exit, quantity AND pnl, opened_at eight
seconds apart). Prices would be wrong here too.

The FIRST close is kept, for the reason the store already decided:
dedupe_recloses keeps the first close of a re-closed position, and the
store resolved this exact pair to store id 128 -- the 08:21:38 close.
This tool makes the feed agree with that decision rather than making a
second, possibly different one.

Nothing is deleted. Removed rows go to
data/trades/quarantined_repeat_closes.jsonl with the reason and the
signal id, and the original file is kept as a .pre_dedupe backup on
the first run that changes anything.
"""

from __future__ import annotations

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import DATA_DIR  # noqa: E402

LEDGER = DATA_DIR / "trades" / "completed_trades.jsonl"
QUARANTINE = DATA_DIR / "trades" / "quarantined_repeat_closes.jsonl"
BACKUP = DATA_DIR / "trades" / "completed_trades.jsonl.pre_dedupe"
REPORT = DATA_DIR / "trades" / "ledger_dedupe_report.json"

REASON = (
    "repeat close of one signal_id: one entry decision journaled more "
    "than once. Collapsed by signal_id (identity), first close kept, to "
    "match the store-side dedupe_recloses decision. Cause fixed in "
    "storage/trade_logger.py (the guard was a construction-time "
    "snapshot and could not see another process's append)."
)


def _rows(path):
    return [
        json.loads(line)
        for line in path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]


def _write(path, records):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, sort_keys=True) + "\n")


def _append(path, records):
    if not records:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as stream:
        for record in records:
            stream.write(json.dumps(record, sort_keys=True) + "\n")


def _closed_key(row):
    """Close instant, for ordering the repeats of one signal."""
    for field in ("closed_at", "time"):
        value = row.get(field)
        if value:
            return str(value)
    return ""


def split_repeat_closes(rows):
    """Return (kept, quarantined). First close of each signal_id kept."""
    seen = set()
    kept, dropped = [], []
    for row in rows:
        signal_id = row.get("signal_id")
        if signal_id and signal_id in seen:
            dropped.append(row)
            continue
        if signal_id:
            seen.add(signal_id)
        kept.append(row)
    return kept, dropped


def main():
    if not LEDGER.exists():
        print(f"no feed at {LEDGER}")
        return 1

    rows = _rows(LEDGER)
    kept, dropped = split_repeat_closes(rows)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "ledger": str(LEDGER),
        "rows_before": len(rows),
        "rows_after": len(kept),
        "repeat_closes_removed": len(dropped),
        "removed": [
            {
                "signal_id": row.get("signal_id"),
                "closed_at": row.get("closed_at"),
                "regime": row.get("regime"),
                "pnl": row.get("pnl"),
            }
            for row in dropped
        ],
        "verdict": (
            "clean: no signal id closed more than once"
            if not dropped
            else f"{len(dropped)} repeat close(s) quarantined"
        ),
    }

    if dropped:
        if not BACKUP.exists():
            BACKUP.write_text(
                "\n".join(json.dumps(r, sort_keys=True) for r in rows) + "\n",
                encoding="utf-8",
            )
        _append(
            QUARANTINE,
            [{**row, "quarantined_reason": REASON} for row in dropped],
        )
        _write(LEDGER, kept)

    REPORT.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )

    print(f"rows before : {report['rows_before']}")
    print(f"rows after  : {report['rows_after']}")
    print(f"removed     : {report['repeat_closes_removed']}")
    for item in report["removed"]:
        print(
            f"  {item['signal_id']} closed_at={item['closed_at']} "
            f"regime={item['regime']} pnl={item['pnl']}"
        )
    print(f"quarantine  : {QUARANTINE}")
    print(f"report      : {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
