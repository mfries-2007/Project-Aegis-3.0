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
4. (2026-10-12) Collapse rows that are a re-close of the SAME position.
   The identity is (symbol, side, opened_at) -- NEVER the prices. A
   first attempt keyed on prices and deleted 9 rows; all 9 were restored
   from data/aegis.db.bak_20261012_223614. See dedupe_recloses for the
   two rows that prove prices are not identity.
5. Report -- never merge -- the difference against the TradeLogger feed,
   data/trades/completed_trades.jsonl (reconcile_against_ledger).

Idempotent: rerunning is a no-op once the table is clean. Take a backup
of data/aegis.db before the first run -- it writes.
"""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from storage.database.trade_database import TradeDatabase  # noqa: E402
from tools.backfill_trade_sizes import backfill_row  # noqa: E402
from core.paths import DATA_DIR  # noqa: E402

ARCHIVE_PATH = DATA_DIR / "trades" / "archived_phantom_trades.jsonl"

# The TradeLogger feed: written at close, and the learning pipeline's
# input. A different population from the store, not a copy of it.
LEDGER_PATH = DATA_DIR / "trades" / "completed_trades.jsonl"

# Where the cross-store reconciliation is written so it can be re-read
# without re-running the script or trusting this console.
REPORT_PATH = DATA_DIR / "trades" / "reconciliation_report.json"


def dedupe_recloses(conn, archive_path=None):
    """Collapse rows that are a re-close of the SAME position.

    Returns ``(duplicates_removed, ambiguous_clusters)``.

    THE IDENTITY IS THE OPEN INSTANT, NOT THE PRICES.

    A first attempt on 2026-10-12 deduped by (symbol, side, entry,
    exit_price) and deleted 9 rows. That rule was WRONG and all 9 were
    restored from the pre-run backup (data/aegis.db.bak_20261012_223614).
    The store's own rows show why:

      ids 128/129  XRPUSD 1.4243 -> 1.4139571428571427
          ``opened_at`` IDENTICAL to the microsecond
          (2026-10-11T22:26:23.783954), and the TradeLogger feed records
          BOTH closes under ONE signal_id (XRPUSD-BUY-79dc898b910c).
          -> ONE position, closed and journaled TWICE.

      ids 130/131  XRPUSD 1.4186 -> 1.4112785714285714
          ``opened_at`` 8.0 SECONDS APART (10:10:04.199278 vs
          10:10:12.202556), and the feed carries TWO signal ids
          (XRPUSD-BUY-c5c77f452adb and XRPUSD-BUY-735e300f6e24).
          -> TWO positions that entered and stopped out at the same
          prices. Deleting one erases a real LOSS, which is the
          dangerous direction for a store used to judge risk.

    So the same prices twice is NOT evidence of one trade. Two closed
    rows are the same trade only when they share the identity of the
    position they came from: ``(symbol, side, opened_at)``.

    Rows written before ``opened_at`` was populated have it NULL, so
    there is NO identity to match on. Those clusters are returned for a
    human to judge and are NEVER deleted.

    When an identity group really is one trade, the FIRST close is kept:
    the position closed once, and any later row is a re-close of a
    position that no longer existed.
    """

    archive_path = Path(archive_path or ARCHIVE_PATH)

    fields = (
        "id", "symbol", "side", "opened_at", "closed_at", "entry",
        "exit_price", "pnl", "quantity", "reason", "leverage",
    )
    rows = conn.execute(
        """
        SELECT id, symbol, side, opened_at, closed_at, entry, exit_price,
               pnl, quantity, reason, leverage
        FROM trades
        WHERE pnl IS NOT NULL
        ORDER BY id
        """
    ).fetchall()
    closed = [dict(zip(fields, row)) for row in rows]

    groups = {}
    unidentified = []
    for record in closed:
        if record["opened_at"]:
            groups.setdefault(
                (record["symbol"], record["side"], record["opened_at"]), []
            ).append(record)
        else:
            unidentified.append(record)

    duplicates = 0
    for members in groups.values():
        if len(members) < 2:
            continue
        first = min(
            members, key=lambda r: (str(r["closed_at"] or ""), r["id"])
        )
        for record in members:
            if record["id"] == first["id"]:
                continue
            archived_record = dict(record)
            archived_record["kept_id"] = first["id"]
            archived_record["archived_reason"] = (
                "re-close of the same position: identical "
                "(symbol, side, opened_at) as id %s -- one position "
                "closed more than once" % first["id"]
            )
            archive_path.parent.mkdir(parents=True, exist_ok=True)
            with archive_path.open("a", encoding="utf-8") as stream:
                stream.write(
                    json.dumps(archived_record, sort_keys=True) + "\n"
                )
            conn.execute("DELETE FROM trades WHERE id = ?", (record["id"],))
            duplicates += 1
    if duplicates:
        conn.commit()

    economic = {}
    for record in unidentified:
        economic.setdefault(
            (
                record["symbol"],
                record["side"],
                record["entry"],
                record["exit_price"],
            ),
            [],
        ).append(record)

    ambiguous = []
    for key, members in sorted(
        economic.items(), key=lambda item: item[1][0]["id"]
    ):
        if len(members) < 2:
            continue
        ambiguous.append(
            {
                "symbol": key[0],
                "side": key[1],
                "entry": key[2],
                "exit_price": key[3],
                "ids": [record["id"] for record in members],
                "closes": [record["closed_at"] for record in members],
                "pnls": [record["pnl"] for record in members],
                "quantities": [record["quantity"] for record in members],
                "note": (
                    "opened_at is NULL, so these rows carry no identity. "
                    "Same entry+exit can be one trade re-recorded or two "
                    "separate trades -- ids 130/131 prove it can be two, "
                    "with opened_at 8s apart and two distinct signal ids. "
                    "NOT deleted; decide with the operator."
                ),
            }
        )
    return duplicates, ambiguous


def _economics(symbol, side, entry, exit_price):
    """The price fingerprint of a trade. A handle for comparison only --
    never an identity, see dedupe_recloses."""

    def rounded(value):
        try:
            return round(float(value), 8)
        except (TypeError, ValueError):
            return None

    return (symbol, side, rounded(entry), rounded(exit_price))


def _write_report(path, report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(report, indent=2, sort_keys=True, default=str) + "\n",
        encoding="utf-8",
    )


def _reconcile_verdict(report):
    problems = []
    if report["ledger_repeat_closes"]:
        problems.append(
            "%d signal id(s) closed more than once"
            % len(report["ledger_repeat_closes"])
        )
    if report["store_ambiguous_clusters"]:
        problems.append(
            "%d store cluster(s) carry no identity to check"
            % len(report["store_ambiguous_clusters"])
        )
    if report["ledger_same_economics_other_signal"]:
        problems.append(
            "%d ledger group(s) share prices across signal ids"
            % len(report["ledger_same_economics_other_signal"])
        )
    if not problems:
        return "clean: no trade counted twice on either side"
    return "review needed: " + "; ".join(problems)


def reconcile_against_ledger(
    conn, ambiguous=(), ledger_path=None, report_path=None
):
    """Cross-check the store's closed rows against the TradeLogger feed.

    READ-ONLY, and deliberately NOT a merge. The two files are different
    populations, not two copies of one:

      - data/aegis.db is the app's trade table: it keeps opened_at and
        closed_at for every path that closes a trade, plus r_multiple
        and regime.
      - data/trades/completed_trades.jsonl is the TradeLogger feed,
        written at close with time/duration/holding_minutes/timeframe
        and carrying signal_id. It is the learning pipeline's input.

    Measured 2026-10-12: the feed held 49 rows over 47 distinct
    (symbol, side, entry, exit) keys, and only 24 of the store's 62
    closed rows matched it. Making the two agree by force would delete
    real rows on one side or invent them on the other, so this REPORTS
    the difference. What it does assert is the invariant both sides must
    satisfy: no trade counted twice.

    The feed's duplicate test is identity too -- signal_id is the entry
    decision, so one signal_id closed twice is one trade journaled twice.
    Measured: XRPUSD-BUY-79dc898b910c, closed 08:21:38 and 08:37:05.
    """

    ledger_path = Path(ledger_path or LEDGER_PATH)
    report_path = Path(report_path or REPORT_PATH)

    report = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "store_ambiguous_clusters": list(ambiguous),
        "ledger_path": str(ledger_path),
        "ledger_rows": 0,
        "ledger_distinct_economics": 0,
        "store_closed_rows": 0,
        "store_distinct_economics": 0,
        "shared_economics_keys": 0,
        "store_only_economics_keys": 0,
        "ledger_only_economics_keys": 0,
        "ledger_repeat_closes": [],
        "ledger_same_economics_other_signal": [],
        "verdict": "",
    }

    store_rows = conn.execute(
        """
        SELECT symbol, side, entry, exit_price
        FROM trades
        WHERE pnl IS NOT NULL
        """
    ).fetchall()
    store_keys = {
        _economics(symbol, side, entry, exit_price)
        for symbol, side, entry, exit_price in store_rows
    }
    report["store_closed_rows"] = len(store_rows)
    report["store_distinct_economics"] = len(store_keys)

    if not ledger_path.exists():
        report["verdict"] = "ledger missing -- nothing to reconcile"
        _write_report(report_path, report)
        return report

    ledger_rows = []
    for line in ledger_path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            ledger_rows.append(json.loads(line))
        except (TypeError, ValueError):
            continue

    ledger_keys = set()
    by_signal = {}
    economic_signals = {}
    for record in ledger_rows:
        entry = record.get("entry")
        if entry is None:
            entry = record.get("entry_price")
        exit_price = record.get("exit")
        if exit_price is None:
            exit_price = record.get("exit_price")
        key = _economics(
            record.get("symbol"), record.get("side"), entry, exit_price
        )
        ledger_keys.add(key)
        signal = record.get("signal_id")
        if signal:
            by_signal.setdefault(signal, []).append(record)
        economic_signals.setdefault(key, set()).add(signal)

    report["ledger_rows"] = len(ledger_rows)
    report["ledger_distinct_economics"] = len(ledger_keys)
    report["shared_economics_keys"] = len(store_keys & ledger_keys)
    report["store_only_economics_keys"] = len(store_keys - ledger_keys)
    report["ledger_only_economics_keys"] = len(ledger_keys - store_keys)

    for signal, members in sorted(by_signal.items()):
        if len(members) < 2:
            continue
        report["ledger_repeat_closes"].append(
            {
                "signal_id": signal,
                "closes": [
                    member.get("closed_at") or member.get("time")
                    for member in members
                ],
                "pnls": [member.get("pnl") for member in members],
                "note": (
                    "ONE entry decision, closed and journaled %d times"
                    % len(members)
                ),
            }
        )

    for key, signals in sorted(
        economic_signals.items(), key=lambda item: str(sorted(item[1]))
    ):
        if len(signals) < 2:
            continue
        report["ledger_same_economics_other_signal"].append(
            {
                "symbol": key[0],
                "side": key[1],
                "entry": key[2],
                "exit_price": key[3],
                "signal_ids": sorted(s for s in signals if s),
                "note": (
                    "same prices under different signal ids: separate "
                    "decisions that landed on the same levels, not one "
                    "trade journaled twice. Reported, never collapsed."
                ),
            }
        )

    report["verdict"] = _reconcile_verdict(report)
    _write_report(report_path, report)
    return report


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

    # 3. Re-recorded CLOSED rows. The rule is in dedupe_recloses: a
    # re-close is proved by the POSITION's identity, not by prices, so
    # rows that merely share prices are reported instead of deleted.
    duplicates, ambiguous = dedupe_recloses(conn)

    total_after = conn.execute("SELECT COUNT(*) FROM trades").fetchone()[0]
    closed_after = conn.execute(
        "SELECT COUNT(*) FROM trades WHERE pnl IS NOT NULL"
    ).fetchone()[0]

    print(
        f"before={total_before} backfilled={backfilled} "
        f"archived={archived} deduped={duplicates} "
        f"after={total_after} closed={closed_after} "
        f"ambiguous={len(ambiguous)}"
    )

    report = reconcile_against_ledger(conn, ambiguous)
    print(
        "ledger reconcile: "
        f"store={report['store_closed_rows']} closed "
        f"({report['store_distinct_economics']} distinct economics), "
        f"ledger={report['ledger_rows']} rows "
        f"({report['ledger_distinct_economics']} distinct), "
        f"shared={report['shared_economics_keys']} "
        f"store_only={report['store_only_economics_keys']} "
        f"ledger_only={report['ledger_only_economics_keys']}"
    )
    print(f"ledger reconcile verdict: {report['verdict']}")
    print(f"report written: {REPORT_PATH}")
    conn.execute("VACUUM")
    conn.commit()


if __name__ == "__main__":
    main()
