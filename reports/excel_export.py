"""
Excel export of completed trades.

Builds a workbook with:
- `Trades` sheet: one row per closed trade (signal-tracked and paper),
  with the PnL column summed in a TOTAL row.
- `Summary` sheet: totals, win rate, fees, and per-strategy /
  per-symbol breakdowns.

PnL semantics follow Schema.md: `pnl` is the realized monetary result
(quantity x price difference net of fees), never the raw price difference.
"""

import csv
from datetime import datetime, timezone
from pathlib import Path

from core.paths import DATA_DIR

from openpyxl import Workbook
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter


TRADE_COLUMNS = [
    "id",
    "timestamp",
    "symbol",
    "strategy",
    "side",
    "regime",
    "mode",
    "quantity",
    "leverage",
    "entry",
    "stop_loss",
    "take_profit",
    "exit_price",
    "fees",
    "pnl_per_unit",
    "pnl",
    "r_multiple",
    "confidence",
    "result",
    "source",
]


def _number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _result_from_pnl(pnl):
    if pnl is None:
        return None
    if pnl > 0:
        return "WIN"
    if pnl < 0:
        return "LOSS"
    return "BREAK EVEN"


def normalize_signal_trade(record):
    """Map a TradeDatabase row into the shared export shape."""
    pnl = _number(record.get("pnl"))
    return {
        "id": record.get("id"),
        "timestamp": record.get("timestamp"),
        # The hold span: both edges travel with the row, or the learning
        # corpus prices every hold as unmeasurable (leakage_safe UNKNOWN,
        # funding unpriceable). None stays None -- an unknown span is
        # never rendered as a zero-length one.
        "opened_at": record.get("opened_at"),
        "closed_at": record.get("closed_at"),
        "symbol": record.get("symbol"),
        "strategy": record.get("strategy"),
        "side": record.get("side"),
        "quantity": _number(record.get("quantity")),
        "leverage": _number(record.get("leverage")),
        "entry": _number(record.get("entry")),
        "intended_entry": _number(record.get("intended_entry")),
        "entry_fill_price": _number(record.get("entry_fill_price")),
        "entry_slippage_bps": _number(record.get("entry_slippage_bps")),
        "stop_loss": _number(record.get("stop_loss")),
        "take_profit": _number(record.get("take_profit")),
        "exit_price": _number(record.get("exit_price")),
        "fees": _number(record.get("fees")) or 0.0,
        "pnl_per_unit": _number(record.get("pnl_per_unit")),
        "pnl": pnl,
        "r_multiple": _number(record.get("r_multiple")),
        "confidence": record.get("confidence"),
        "result": record.get("result") or _result_from_pnl(pnl),
        # DEMO rows (demo-account closes) vs SIGNAL (app signal path)
        # keep separate evidence populations.
        "source": record.get("source") or "SIGNAL",
        "regime": record.get("regime"),
        "mode": record.get("trade_mode") or record.get("mode"),
    }


def normalize_paper_trade(record):
    """Map a paper-trade state record into the shared export shape."""
    pnl = _number(record.get("realized_pnl"))
    metadata = record.get("metadata") or {}
    return {
        "id": record.get("id"),
        "timestamp": record.get("closed_at") or record.get("opened_at"),
        # Paper storage already carries the true hold span.
        "opened_at": record.get("opened_at"),
        "closed_at": record.get("closed_at"),
        "symbol": record.get("symbol"),
        "strategy": record.get("strategy") or metadata.get("strategy") or "",
        "side": record.get("side"),
        "quantity": _number(record.get("remaining_quantity")),
        "leverage": _number(record.get("leverage")),
        "entry": _number(record.get("entry_price")),
        "stop_loss": _number(record.get("stop_loss")),
        "take_profit": _number(record.get("take_profit")),
        "exit_price": _number(record.get("exit_price")),
        "fees": _number(record.get("fees")) or 0.0,
        "pnl_per_unit": None,
        "pnl": pnl,
        "r_multiple": None,
        "confidence": metadata.get("confidence"),
        "result": record.get("close_reason") or _result_from_pnl(pnl),
        # The barrier-exit reason ("STOP_LOSS"/"TAKE_PROFIT") travels
        # under its own name: the trainer's triple-barrier weights key
        # off exit_reason, not the result label.
        "exit_reason": record.get("close_reason"),
        "regime": (metadata.get("regime") or "")
        if isinstance(metadata.get("regime"), str)
        else "",
        "mode": metadata.get("session") or "",
        "source": str(
            metadata.get("source", "PAPER")
        ),
    }


def _load_rows(completed_trades=None, paper_trades=None):
    if completed_trades is None:
        from storage.database.trade_database import TradeDatabase

        completed_trades = TradeDatabase().all()

    if paper_trades is None:
        from paper_trading.storage import PaperTradeStorage

        paper_trades = PaperTradeStorage().load_latest()

    rows = [
        normalize_signal_trade(record)
        for record in completed_trades
        if record.get("exit_price") is not None
    ]
    rows += [
        normalize_paper_trade(record)
        for record in paper_trades
        if str(record.get("status", "")).upper() == "CLOSED"
    ]
    rows.sort(key=lambda row: row.get("timestamp") or "")
    return rows


def summarize(rows):
    """Aggregate statistics for the Summary sheet."""
    total_pnl = sum(row["pnl"] or 0.0 for row in rows)
    total_fees = sum(row["fees"] or 0.0 for row in rows)
    wins = sum(1 for row in rows if (row["pnl"] or 0.0) > 0)
    losses = sum(1 for row in rows if (row["pnl"] or 0.0) < 0)

    def group(key):
        groups = {}
        for row in rows:
            name = row.get(key) or "UNKNOWN"
            entry = groups.setdefault(
                name, {"trades": 0, "pnl": 0.0, "wins": 0}
            )
            entry["trades"] += 1
            pnl = row["pnl"] or 0.0
            entry["pnl"] += pnl
            if pnl > 0:
                entry["wins"] += 1
        return groups

    return {
        "trades": len(rows),
        "total_pnl": total_pnl,
        "total_fees": total_fees,
        "wins": wins,
        "losses": losses,
        "win_rate": (wins / len(rows) * 100) if rows else 0.0,
        "by_strategy": group("strategy"),
        "by_symbol": group("symbol"),
        "by_source": group("source"),
    }


def _autosize(sheet, minimum=10, maximum=42):
    for columns in sheet.columns:
        width = max(
            len(str(cell.value)) if cell.value is not None else 0
            for cell in columns
        )
        sheet.column_dimensions[
            get_column_letter(columns[0].column)
        ].width = max(minimum, min(width + 2, maximum))


def _write_group_tables(sheet, start_row, title, groups):
    sheet.cell(row=start_row, column=1, value=title).font = Font(bold=True)
    header = start_row + 1
    for column, name in enumerate(
        ("name", "trades", "pnl", "win_rate_%"), start=1
    ):
        sheet.cell(row=header, column=column, value=name).font = Font(bold=True)
    for index, (name, entry) in enumerate(
        sorted(groups.items(), key=lambda item: item[1]["pnl"], reverse=True),
        start=1,
    ):
        row = header + index
        sheet.cell(row=row, column=1, value=name)
        sheet.cell(row=row, column=2, value=entry["trades"])
        sheet.cell(row=row, column=3, value=round(entry["pnl"], 8))
        rate = entry["wins"] / entry["trades"] * 100 if entry["trades"] else 0.0
        sheet.cell(row=row, column=4, value=round(rate, 1))
    return header + len(groups) + 2


def build_workbook(rows):
    """Build the openpyxl workbook for the given normalized trade rows."""
    workbook = Workbook()
    stats = summarize(rows)

    trades_sheet = workbook.active
    trades_sheet.title = "Trades"
    trades_sheet.append(TRADE_COLUMNS)
    for row in rows:
        trades_sheet.append([row.get(column) for column in TRADE_COLUMNS])
    total_row = trades_sheet.max_row + 1
    trades_sheet.cell(row=total_row, column=1, value="TOTAL")
    trades_sheet.cell(
        row=total_row,
        column=TRADE_COLUMNS.index("fees") + 1,
        value=round(stats["total_fees"], 8),
    )
    trades_sheet.cell(
        row=total_row,
        column=TRADE_COLUMNS.index("pnl") + 1,
        value=round(stats["total_pnl"], 8),
    )
    for cell in trades_sheet[total_row]:
        cell.font = Font(bold=True)
    trades_sheet.freeze_panes = "A2"
    _autosize(trades_sheet)

    summary_sheet = workbook.create_sheet("Summary")
    labels = [
        (
            "Generated (UTC)",
            datetime.now(timezone.utc).isoformat(timespec="seconds"),
        ),
        ("Closed trades", stats["trades"]),
        ("Total PnL", round(stats["total_pnl"], 8)),
        ("Total fees", round(stats["total_fees"], 8)),
        ("Wins", stats["wins"]),
        ("Losses", stats["losses"]),
        ("Win rate %", round(stats["win_rate"], 1)),
    ]
    for index, (label, value) in enumerate(labels, start=1):
        summary_sheet.cell(row=index, column=1, value=label).font = Font(bold=True)
        summary_sheet.cell(row=index, column=2, value=value)

    next_row = len(labels) + 2
    next_row = _write_group_tables(
        summary_sheet, next_row, "By strategy", stats["by_strategy"]
    )
    next_row = _write_group_tables(
        summary_sheet, next_row, "By symbol", stats["by_symbol"]
    )
    _write_group_tables(
        summary_sheet, next_row, "By source", stats["by_source"]
    )
    _autosize(summary_sheet, minimum=14)

    return workbook


def export_trades_workbook(
    destination=None,
    completed_trades=None,
    paper_trades=None,
):
    """
    Write the trades workbook and return its path.

    Sources default to the live stores: the SQLite `trades` table for
    signal-tracked trades and `data/paper_trading/trades.jsonl` for
    paper trades.
    """
    rows = _load_rows(completed_trades, paper_trades)

    if destination is None:
        destination = (
            DATA_DIR
            / "exports"
            / f"trades_{datetime.now().strftime('%Y%m%d_%H%M%S')}.xlsx"
        )
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)

    build_workbook(rows).save(destination)
    return destination


def export_trades_csv(destination, rows):
    """Write the same normalized rows as CSV (fallback without openpyxl)."""
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=TRADE_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return destination


def main():
    path = export_trades_workbook()
    rows = _load_rows()
    stats = summarize(rows)
    print(f"Exported {stats['trades']} closed trades to {path}")
    print(f"Total PnL: {stats['total_pnl']:.2f} (fees {stats['total_fees']:.2f})")
    return path


if __name__ == "__main__":
    main()
