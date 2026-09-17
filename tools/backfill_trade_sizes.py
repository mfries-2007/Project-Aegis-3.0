"""
Backfill size-derived fields on legacy trade records.

Old records stored `pnl` as the raw price difference (entry -> exit)
because quantity and leverage were never saved. This tool rewrites those
records under documented assumptions so the history becomes usable for
research:

    quantity   per-symbol minimum lot from config/instruments.py
               (BTCUSD 0.001 BTC, ETHUSD 0.01 ETH)
    leverage   1

Every updated record keeps its original per-unit price difference in
`pnl_per_unit`, so the original information is preserved and the
assumption can be re-derived later. Both upstream trade feeds are healed
with the SAME math (compute_correction):

- SQLite `trades` table (data/aegis.db) via update_size_columns;
- `data/trades/completed_trades.jsonl` (TradeLogger feed), rewritten
  in place line-by-line so untouched lines keep their exact bytes.

Records already sized BELOW the symbol's minimum lot are re-stamped
(corrected), so earlier mistakes (e.g. applying the BTC lot to ETH
rows) are fixed by re-running this tool.

Preview by default; pass --apply to write changes.

    python -m tools.backfill_trade_sizes            # preview counts
    python -m tools.backfill_trade_sizes --apply    # write corrections
"""

import json
import sys
from pathlib import Path

from config.constants import DEFAULT_FEE_RATE
from config.instruments import lot_size
from core.paths import DATA_DIR
from storage.database.trade_database import TradeDatabase
from storage.size_math import compute_correction

ASSUMED_LEVERAGE = 1.0
JSONL_PATH = DATA_DIR / "trades" / "completed_trades.jsonl"


def correction_for_record(record, fee_rate=DEFAULT_FEE_RATE):
    """
    Corrected size fields for one legacy record (either feed), or None
    when it must be left alone.

    Rules:
    - no entry or exit (still open / broken): untouched
    - already sized at or above the symbol's minimum lot: untouched
      (fill-only-missing for real quantities)
    - sized BELOW the symbol minimum (or unsized): corrected — this
      re-stamps rows a previous symbol-blind pass under-sized.
    """
    entry = record.get("entry")
    exit_price = record.get("exit_price", record.get("exit"))
    if entry is None or exit_price is None:
        return None

    symbol = record.get("symbol") or "BTCUSD"
    min_lot = lot_size(symbol)
    if not min_lot:
        # Unknown symbol: cannot responsibly assume a size.
        return None

    quantity = record.get("quantity")
    if quantity is not None and float(quantity) >= min_lot:
        return None

    return compute_correction(
        record.get("side"),
        entry,
        exit_price,
        symbol=symbol,
        stop=record.get("stop_loss"),
        fee_rate=fee_rate,
    )


def backfill_row(row, fee_rate=DEFAULT_FEE_RATE):
    """
    Compute corrected fields for one legacy SQLite row.

    Returns the (quantity, leverage, fees, pnl, pnl_per_unit, r_multiple,
    result, id) tuple for update_size_columns, or None when the row must
    be left untouched.
    """
    correction = correction_for_record(row, fee_rate=fee_rate)
    if correction is None:
        return None

    return (
        correction["quantity"],
        correction["leverage"],
        correction["fees"],
        correction["pnl"],
        correction["pnl_per_unit"],
        correction["r_multiple"],
        correction["result"],
        row["id"],
    )


def heal_jsonl_record(record, fee_rate=DEFAULT_FEE_RATE):
    """
    Corrected size fields for one completed_trades.jsonl record, or None
    when it must be left alone (see correction_for_record rules).
    """
    return correction_for_record(record, fee_rate=fee_rate)


def heal_jsonl_file(path=JSONL_PATH, fee_rate=DEFAULT_FEE_RATE, apply=False):
    """
    Scan (and optionally rewrite) the JSONL trade feed.

    Rewrites only lines that changed, so untouched records keep their
    exact original bytes. Returns (scanned, healed) counts.
    """
    path = Path(path)
    if not path.exists():
        return 0, 0

    scanned = 0
    healed = 0
    output = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        if not raw.strip():
            continue
        scanned += 1
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            output.append(raw)
            continue

        correction = heal_jsonl_record(record, fee_rate=fee_rate)
        if correction is None:
            output.append(raw)
            continue

        record.update(
            {
                "quantity": correction["quantity"],
                "leverage": correction["leverage"],
                "fees": correction["fees"],
                "pnl": correction["pnl"],
                "pnl_per_unit": correction["pnl_per_unit"],
                "result": correction["result"],
            }
        )
        output.append(json.dumps(record))
        healed += 1

    if apply and healed:
        path.write_text("\n".join(output) + "\n", encoding="utf-8")

    return scanned, healed


def main(argv):
    apply_changes = "--apply" in argv

    # ---------------------------------------------------------
    # SQLite trades table
    # ---------------------------------------------------------

    database = TradeDatabase()

    # Superset selector: unsized OR sized below any symbol minimum —
    # the per-symbol decision happens in correction_for_record.
    rows = database.rows_below_minimum()
    correctable = [backfill_row(row) for row in rows]
    correctable = [correction for correction in correctable if correction]

    print(f"Legacy records missing size: {len(rows)}")
    print(f"Correctable: {len(correctable)}")
    print(
        f"Assumption: per-symbol minimum lots from config/instruments.py "
        f"(BTCUSD 0.001, ETHUSD 0.01), leverage={ASSUMED_LEVERAGE}, "
        f"fee_rate={DEFAULT_FEE_RATE}"
    )

    if not correctable:
        print("Nothing to backfill in the trades table.")
    elif not apply_changes:
        print("Preview only. Re-run with --apply to write corrections.")
    else:
        for correction in correctable:
            # backfill_row returns (quantity, leverage, fees, pnl,
            # pnl_per_unit, r_multiple, result, id); update_size_columns
            # takes (trade_id, quantity, ...). Map explicitly — a naive
            # splat reversed the order and silently updated zero rows.
            quantity, leverage, fees, pnl, pnl_per_unit, r_multiple, result, trade_id = correction
            database.update_size_columns(
                trade_id,
                quantity,
                leverage,
                fees,
                pnl,
                pnl_per_unit,
                r_multiple,
                result,
            )
        print(f"Updated {len(correctable)} records in {database.DB_PATH}")

    # ---------------------------------------------------------
    # completed_trades.jsonl (same math, independent of the table)
    # ---------------------------------------------------------

    scanned, healed = heal_jsonl_file(apply=apply_changes)
    print(f"JSONL records scanned: {scanned}")
    print(f"JSONL records correctable: {healed}")
    if healed and not apply_changes:
        print("Preview only. Re-run with --apply to write corrections.")
    elif apply_changes:
        print(f"Updated {healed} records in {JSONL_PATH}")

    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
