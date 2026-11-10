"""P0.2 adjudication: archive the 4 operator-approved phantom rows.

Operator decision recorded 2026-10-18 against
docs/P0_2_ADJUDICATION_SHEET_2026_10_18.md ("Apply recommended"):

    archive 106, 107  - BTC re-records of id 105 (identical economics,
                        second/third writes 13 min / 55 s later)
    archive 108       - XRP unit-corrupted twin of 109 (+731.04 /
                        36,978 units on a sub-$5 account, impossible)
    archive 110       - SOL unit-corrupted twin of 111 (-332.30 /
                        65.44 fees on a sub-$5 account, impossible)
    keep 105, 114, 109, 111 and both ambiguous clusters (58/59, 112/113)

Same shape as tools/reconcile_trades_db.py's sanctioned archivals: the full
row is appended to data/trades/archived_phantom_trades.jsonl with a reason
and the kept id (provenance preserved; nothing destroyed), then the row is
removed from the store. The store is copied to
data/aegis.db.pre_p0_adjudication before the first change.

FAIL CLOSED: every expected row is verified (id present, symbol, quantity,
pnl within tolerance, and the kept partner still in the store) BEFORE any
write. A reused id or a store that has moved on aborts with exit 1 and
changes nothing.
"""

from __future__ import annotations

import json
import shutil
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core.paths import DATA_DIR  # noqa: E402

DB = DATA_DIR / "aegis.db"
ARCHIVE = DATA_DIR / "trades" / "archived_phantom_trades.jsonl"
BACKUP = DATA_DIR / "aegis.db.pre_p0_adjudication"
REPORT = DATA_DIR / "trades" / "p0_adjudication_report.json"
SHEET = "docs/P0_2_ADJUDICATION_SHEET_2026_10_18.md"

# id -> (symbol, quantity, pnl, kept_id, why)
APPROVED = {
    106: ("BTCUSD", 0.005, 0.145705, 105,
          "re-record of the same DEMO FILL as id 105 (identical qty/strategy/"
          "economics; second write 13 min after the first)"),
    107: ("BTCUSD", 0.005, 0.145705, 105,
          "re-record of the same DEMO FILL as id 105 (third write, 55 s "
          "after id 106)"),
    108: ("XRPUSD", 36978.0, 731.04376639, 109,
          "unit-corrupted twin of id 109: 36,978 units / +731.04 / 65.76 "
          "fees impossible on the sub-$5 account (checklist row 0.2 phantom "
          "evidence); the feasible booking of the same decision is id 109"),
    110: ("SOLUSD", 459.0, -332.29515597, 111,
          "unit-corrupted twin of id 111: -332.30 pnl / 65.44 fees "
          "impossible on the sub-$5 account; the feasible booking of the "
          "same decision is id 111"),
}

REASON_PREFIX = (
    "P0.2 operator adjudication 2026-10-18 (approved against "
    f"{SHEET}): "
)


def main() -> int:
    if not DB.exists():
        print(f"store not found: {DB}")
        return 1

    conn = sqlite3.connect(DB)
    conn.row_factory = sqlite3.Row

    # ---- pre-check everything before writing anything -------------
    problems = []
    for row_id, (symbol, qty, pnl, kept_id, _) in APPROVED.items():
        row = conn.execute(
            "SELECT id, symbol, quantity, pnl FROM trades WHERE id = ?",
            (row_id,),
        ).fetchone()
        if row is None:
            problems.append(f"id {row_id}: not in the store")
            continue
        if row["symbol"] != symbol:
            problems.append(
                f"id {row_id}: symbol {row['symbol']} != expected {symbol}"
            )
        if abs((row["quantity"] or 0) - qty) > 1e-9:
            problems.append(
                f"id {row_id}: quantity {row['quantity']} != expected {qty}"
            )
        if abs((row["pnl"] or 0) - pnl) > 1e-6:
            problems.append(
                f"id {row_id}: pnl {row['pnl']} != expected {pnl}"
            )
        kept = conn.execute(
            "SELECT id FROM trades WHERE id = ?", (kept_id,)
        ).fetchone()
        if kept is None:
            problems.append(
                f"id {row_id}: kept partner {kept_id} is missing from the store"
            )
    if problems:
        print("PRE-CHECK FAILED - nothing was changed:")
        for problem in problems:
            print(f"  {problem}")
        return 1

    # ---- backup, then archive+delete -------------------------------
    if not BACKUP.exists():
        conn.close()
        shutil.copyfile(DB, BACKUP)
        conn = sqlite3.connect(DB)
        conn.row_factory = sqlite3.Row
        print(f"backup: {BACKUP}")

    ARCHIVE.parent.mkdir(parents=True, exist_ok=True)
    archived = 0
    with ARCHIVE.open("a", encoding="utf-8") as stream:
        for row_id, (symbol, qty, pnl, kept_id, why) in APPROVED.items():
            record = dict(
                conn.execute(
                    "SELECT * FROM trades WHERE id = ?", (row_id,)
                ).fetchone()
            )
            record["kept_id"] = kept_id
            record["archived_reason"] = REASON_PREFIX + why
            stream.write(json.dumps(record, sort_keys=True) + "\n")
            conn.execute("DELETE FROM trades WHERE id = ?", (row_id,))
            archived += 1
            print(f"archived id {row_id} ({symbol}) -> kept id {kept_id}")
    conn.commit()

    total = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    closed = conn.execute(
        "SELECT COUNT(*) FROM trades WHERE pnl IS NOT NULL"
    ).fetchone()[0]
    conn.close()

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "sheet": SHEET,
        "decision": "operator approved 'Apply recommended' 2026-10-18",
        "archived_ids": sorted(APPROVED),
        "kept_ids": sorted(v[3] for v in APPROVED.values()),
        "rows_archived": archived,
        "store_rows_after": total,
        "store_closed_after": closed,
        "backup": str(BACKUP),
    }
    REPORT.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    print(f"archived={archived} store_after={total} closed={closed}")
    print(f"report: {REPORT}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
