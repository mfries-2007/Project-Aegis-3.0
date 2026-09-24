"""
One-time A2 reconciliation of data/aegis.db (trades table).

History: TradeDatabase.save() was INSERT-only, so every stop-move or
close appended a new row. The 53 rows with result=NULL and no exit are
phantom twins (41 open-leg copies of closed trades + later stop-move
copies) plus genuinely-stale entries, not closed trades — the learning
store already holds all 41 closed trades (verified by entry/exit join).

Steps:
1. Backfill quantity/leverage/fees/pnl/r_multiple/result on closed rows
   missing size columns (reuses backfill_trade_sizes math).
2. Archive every row where result IS NULL AND exit_price IS NULL to
   data/trades/archived_phantom_trades.jsonl (provenance kept).
3. Delete them from the live table; VACUUM.

Idempotent: rerunning is a no-op once the table is clean.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from storage.database.trade_database import TradeDatabase  # noqa: E402
from tools.backfill_trade_sizes import backfill_row  # noqa: E402
from core.paths import DATA_DIR  # noqa: E402

ARCHIVE_PATH = DATA_DIR / "trades" / "archived_phantom_trades.jsonl"


def main():
    db = TradeDatabase()
    conn = db.connection

    total_before = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]

    # 1. Size backfill for closed rows missing quantity (same math the
    # standalone backfill tool uses; backfill_row returns the 8-tuple
    # update_size_columns consumes, or None).
    cursor = conn.execute(
        """
        SELECT id, symbol, side, entry, exit_price, pnl_per_unit, pnl,
               r_multiple, stop_loss, quantity, leverage, fees, result
        FROM trades
        WHERE pnl IS NOT NULL AND quantity IS NULL
        """
    )
    backfilled = 0
    for row in cursor.fetchall():
        (
            trade_id, symbol, side, entry, exit_price, pnl_per_unit,
            pnl, r_multiple, stop_loss, quantity, leverage, fees, result,
        ) = row
        record = {
            "id": trade_id,
            "symbol": symbol,
            "side": side,
            "entry": entry,
            "exit_price": exit_price,
            "pnl_per_unit": pnl_per_unit,
            "pnl": pnl,
            "r_multiple": r_multiple,
            "stop_loss": stop_loss,
            "quantity": quantity,
            "leverage": leverage,
            "fees": fees,
            "result": result,
        }
        correction = backfill_row(record)
        if not correction:
            continue
        (
            quantity, leverage, fees, pnl, pnl_per_unit, r_multiple,
            result, _row_id,
        ) = correction
        db.update_size_columns(
            trade_id,
            quantity,
            leverage,
            fees,
            pnl,
            pnl_per_unit,
            r_multiple,
            result,
        )
        backfilled += 1

    # 2. Archive phantom/stale rows: result IS NULL AND exit IS NULL.
    rows = conn.execute(
        """
        SELECT * FROM trades
        WHERE result IS NULL AND exit_price IS NULL
        ORDER BY id
        """
    ).fetchall()
    columns = [
        d[0]
        for d in (conn.execute("SELECT * FROM trades LIMIT 0").description)
    ]
    archived = 0
    if rows:
        ARCHIVE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with ARCHIVE_PATH.open("a", encoding="utf-8") as stream:
            for row in rows:
                record = dict(zip(columns, row))
                record["archived_reason"] = (
                    "A2 reconciliation: result/exit both NULL — phantom "
                    "twin or stale open from the INSERT-only close bug"
                )
                stream.write(json.dumps(record, sort_keys=True) + "\n")
                conn.execute("DELETE FROM trades WHERE id = ?", (record["id"],))
                archived += 1
        conn.commit()

    total_after = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    closed_after = conn.execute(
        "SELECT COUNT(*) FROM trades WHERE pnl IS NOT NULL"
    ).fetchone()[0]

    print(
        f"before={total_before} backfilled={backfilled} "
        f"archived={archived} after={total_after} closed={closed_after}"
    )
    conn.execute("VACUUM")
    conn.commit()


if __name__ == "__main__":
    main()
