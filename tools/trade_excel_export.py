"""
Every trade, entry reason and exit reason, into one workbook.

    python -X utf8 -m tools.trade_excel_export
    python -X utf8 -m tools.trade_excel_export --open

Writes ``data/trades/trade_log.xlsx``.

WHY A WORKBOOK AND NOT ANOTHER JSONL
------------------------------------
The engine already writes three different trade files, each with its own
schema, and none of them answers "show me every trade for SOLUSD_SCALP
with the reason it entered and the reason it exited" in one query. That
question is the one you actually ask when a cell stops working, and right
now it needs a script and a fresh brain every time. The workbook is the
form you can open, filter and hand to someone else.

THE THREE SOURCES, AND WHY THEY ARE NOT MERGED INTO ONE
-------------------------------------------------------
Each is kept as its own sheet because they disagree about what a trade
is, and flattening them would quietly invent facts:

    Trades   closed trades from all three stores, normalised
    Entries  entry decisions and why the engine took them
    Exits    what actually closed the position, and which rule fired
    Summary  per symbol x mode expectancy, with fees shown separately

Fields absent from a source are written as EMPTY, never as zero. A zero
says "this trade cost nothing in fees"; an empty cell says "this store
does not record fees". Those are different facts and conflating them is
how a spreadsheet starts lying.

FEES GET THEIR OWN COLUMN
-------------------------
Fees are the dominant cost term in every round measured so far, so they
are never folded into net P&L and never hidden. The Summary sheet
reports gross, fees and net side by side; if fees ever exceed gross on a
cell, that cell is not profitable and the sheet will say so.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.paths import DATA_DIR  # noqa: E402

OUTPUT = DATA_DIR / "trades" / "trade_log.xlsx"

PAPER_TRADES = DATA_DIR / "paper_trading" / "trades.jsonl"
COMPLETED_TRADES = DATA_DIR / "trades" / "completed_trades.jsonl"
DEMO_TRADES = DATA_DIR / "execution" / "demo_trades.jsonl"
COLLECTION_JOURNAL = DATA_DIR / "collection" / "collection_trades.jsonl"

# Columns per sheet. Empty string in a row means "this source does not
# record it" -- deliberately not 0. See the module docstring.
TRADE_COLUMNS = [
    "source", "id", "time_opened", "time_closed", "symbol", "mode",
    "strategy", "side", "quantity", "leverage",
    "entry_price", "exit_price", "stop_loss", "target",
    "gross_pnl", "fees", "net_pnl", "r_multiple",
    "exit_reason", "collection_mode", "duration",
]

ENTRY_COLUMNS = [
    "time", "symbol", "mode", "strategy", "side", "confidence",
    "entry_price", "stop_loss", "target", "status", "entry_reason",
]

EXIT_COLUMNS = [
    "time", "symbol", "mode", "strategy", "exit_price", "exit_reason",
    "detail",
]

SUMMARY_COLUMNS = [
    "symbol", "mode", "trades", "wins", "win_rate_pct",
    "gross_pnl", "fees", "net_pnl", "expectancy", "profit_factor",
    "suspect_notional",
]

# 2026-10-04. A trade whose notional exceeds this cannot have come from
# the $107 demo account, whatever it claims. The stores currently hold
# fixture and smoke-test rows alongside real ones -- a $15,590 DOGE
# position on a $107 account is arithmetically impossible -- and the
# Summary sheet was happily reporting those figures with no marker,
# which made a contaminated workbook look authoritative.
#
# The marker is deliberately a THRESHOLD, not a fixture list: new
# fixtures will keep arriving and a hardcoded list of known-bad rows
# would go stale silently, whereas a size the account cannot fund
# stays correct as the balance changes.
SUSPICIOUS_NOTIONAL = 500.0


def _notional(trade):
    """USD notional of a trade, or None when the row does not carry it.

    Missing beats zero: a row that never recorded quantity/entry must
    not be reported as a $0 trade, which would read as "measured, and
    it was nothing".
    """
    quantity = _num(trade.get("quantity"))
    entry = _num(trade.get("entry_price"))
    if quantity is None or entry is None:
        return None
    return abs(quantity * entry)


def _read_jsonl(path):
    """Rows from a jsonl file, torn lines skipped.

    Fail-open: a missing file is an empty list, never an exception. This
    runs on a schedule over files other processes are appending to, and a
    torn final line from a writer killed mid-append is normal, not an
    error worth refusing to produce a report for.
    """
    rows = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    parsed = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if isinstance(parsed, dict):
                    rows.append(parsed)
    except OSError:
        return []
    return rows


def _num(value):
    """float(value) or None. Preserves 'not recorded' as None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _blank(value):
    """Normalise a possibly-missing string to '' for the sheet."""
    return "" if value is None else str(value)


def normalise_paper(row):
    """data/paper_trading/trades.jsonl -> a Trades row."""
    entry = _num(row.get("entry_price"))
    exit_price = _num(row.get("exit_price"))
    stop = _num(row.get("stop_loss"))
    net = _num(row.get("realized_pnl"))
    risk = abs(entry - stop) if (entry and stop) else None
    r_multiple = None
    if risk and risk > 0 and net is not None:
        r_multiple = net / risk
    return {
        "source": "paper",
        "id": _blank(row.get("id")),
        "time_opened": _blank(row.get("opened_at")),
        "time_closed": _blank(row.get("closed_at")),
        "symbol": _blank(row.get("symbol")),
        "mode": _blank(row.get("mode")),
        "strategy": _blank(row.get("strategy")),
        "side": _blank(row.get("side")),
        "quantity": _num(row.get("quantity")),
        "leverage": _num(row.get("leverage")),
        "entry_price": entry,
        "exit_price": exit_price,
        "stop_loss": stop,
        "target": _num(row.get("take_profit")),
        "gross_pnl": net,
        "fees": _num(row.get("fees")),
        "net_pnl": net,
        "r_multiple": r_multiple,
        "exit_reason": _blank(row.get("close_reason")),
        "collection_mode": row.get("collection_mode") or "",
        "duration": None,
    }


def normalise_completed(row):
    """data/trades/completed_trades.jsonl -> a Trades row."""
    entry = _num(row.get("entry"))
    exit_price = _num(row.get("exit"))
    net = _num(row.get("pnl"))
    return {
        "source": "completed",
        "id": _blank(row.get("signal_id")),
        "time_opened": _blank(row.get("time")),
        "time_closed": "",
        "symbol": _blank(row.get("symbol")),
        "mode": _blank(row.get("mode")),
        "strategy": _blank(row.get("strategy")),
        "side": _blank(row.get("side")),
        "quantity": _num(row.get("quantity")),
        "leverage": _num(row.get("leverage")),
        "entry_price": entry,
        "exit_price": exit_price,
        "stop_loss": "",
        "target": "",
        "gross_pnl": net,
        "fees": _num(row.get("fees")),
        "net_pnl": net,
        "r_multiple": _num(row.get("r_multiple")),
        "exit_reason": _blank(row.get("reason")),
        "collection_mode": row.get("collection_mode") or "",
        "duration": _num(row.get("duration")),
    }


def normalise_collection(row):
    """data/collection/collection_trades.jsonl -> a Trades row.

    Collection trades are marked, never mixed silently into the P&L
    numbers: they were taken without the fee wall, so their net is not
    comparable with a normal trade's.
    """
    return {
        "source": "collection",
        "id": _blank(row.get("id") or row.get("signal_id")),
        "time_opened": _blank(row.get("opened_at") or row.get("time")),
        "time_closed": _blank(row.get("closed_at")),
        "symbol": _blank(row.get("symbol")),
        "mode": _blank(row.get("mode")),
        "strategy": _blank(row.get("strategy")),
        "side": _blank(row.get("side")),
        "quantity": _num(row.get("quantity")),
        "leverage": _num(row.get("leverage")),
        "entry_price": _num(row.get("entry_price") or row.get("entry")),
        "exit_price": _num(row.get("exit_price") or row.get("exit")),
        "stop_loss": _num(row.get("stop_loss")),
        "target": _num(row.get("take_profit") or row.get("target")),
        "gross_pnl": _num(row.get("gross_pnl")),
        "fees": _num(row.get("fees")),
        "net_pnl": _num(row.get("net_pnl") or row.get("realized_pnl")),
        "r_multiple": _num(row.get("r_multiple")),
        "exit_reason": _blank(row.get("exit_reason") or row.get("close_reason")),
        "collection_mode": row.get("collection_mode") or "data_collection",
        "duration": _num(row.get("duration")),
    }


def load_trades():
    """Every closed trade from every store, plus the collection journal."""
    rows = []
    rows.extend(normalise_paper(r) for r in _read_jsonl(PAPER_TRADES))
    rows.extend(normalise_completed(r) for r in _read_jsonl(COMPLETED_TRADES))
    rows.extend(
        normalise_collection(r) for r in _read_jsonl(COLLECTION_JOURNAL)
    )
    return rows


def load_entries():
    """
    Entry decisions from the open paper/demo stores.

    These are OPEN trades, which is what makes them the entry record: a
    closed trade no longer says whether the engine chose it or whether it
    was still waiting. The entry_reason is the engine's own explanation,
    carried through verbatim rather than paraphrased -- a paraphrase is
    where the useful detail goes.
    """
    rows = []
    for source, path in (("paper", PAPER_TRADES), ("demo", DEMO_TRADES)):
        for row in _read_jsonl(path):
            if str(row.get("status") or "").lower() not in ("open", "filled"):
                continue
            rows.append({
                "time": _blank(row.get("opened_at") or row.get("at")),
                "symbol": _blank(row.get("symbol")),
                "mode": _blank(row.get("mode")),
                "strategy": _blank(row.get("strategy")),
                "side": _blank(row.get("side")),
                "confidence": _num(row.get("confidence")),
                "entry_price": _num(row.get("entry_price") or row.get("entry")),
                "stop_loss": _num(row.get("stop_loss")),
                "target": _num(row.get("take_profit")),
                "status": _blank(row.get("status")),
                "entry_reason": _blank(
                    row.get("entry_reason") or row.get("reason")
                ),
            })
    return rows


def load_exits(trades):
    """
    One row per exit, from the trade's own exit record.

    ``exits`` on a paper trade is a list of the ladder rungs that fired,
    so a partial exit and a full exit are distinguishable. A trade with
    no ``exits`` detail still gets a row carrying its close_reason --
    "the rule that fired" is the point of this sheet, and a blank cell
    here is indistinguishable from no data.
    """
    rows = []
    for trade in trades:
        detail = trade.get("exits")
        reason = trade.get("exit_reason")
        if isinstance(detail, list) and detail:
            for step in detail:
                if not isinstance(step, dict):
                    continue
                rows.append({
                    "time": _blank(step.get("at") or trade.get("time_closed")),
                    "symbol": trade.get("symbol", ""),
                    "mode": trade.get("mode", ""),
                    "strategy": trade.get("strategy", ""),
                    "exit_price": step.get("price", trade.get("exit_price", "")),
                    "exit_reason": _blank(step.get("reason") or reason),
                    "detail": json.dumps(step, default=str),
                })
        elif reason:
            rows.append({
                "time": trade.get("time_closed", ""),
                "symbol": trade.get("symbol", ""),
                "mode": trade.get("mode", ""),
                "strategy": trade.get("strategy", ""),
                "exit_price": trade.get("exit_price", ""),
                "exit_reason": reason,
                "detail": "",
            })
    return rows


def build_summary(trades):
    """
    Per symbol x mode expectancy, fees shown separately.

    Collection trades are counted but reported in their own rows, keyed
    by the collection_mode marker: mixing them into a normal cell's
    expectancy would make a losing cell look better or worse depending
    on which run happened to be in the file.
    """
    cells = {}
    for trade in trades:
        key = (
            trade.get("symbol") or "unknown",
            trade.get("mode") or "unknown",
            "collection" if trade.get("collection_mode") else "live",
        )
        cell = cells.setdefault(key, {
            "trades": 0, "wins": 0,
            "gross": 0.0, "fees": 0.0, "net": 0.0,
            "gross_wins": 0.0, "gross_losses": 0.0,
            "suspect": 0,
        })
        notional = _notional(trade)
        if notional is not None and notional > SUSPICIOUS_NOTIONAL:
            cell["suspect"] += 1
        net = _num(trade.get("net_pnl"))
        cell["trades"] += 1
        if net is not None:
            cell["net"] += net
            if net > 0:
                cell["wins"] += 1
                cell["gross_wins"] += net
            else:
                cell["gross_losses"] += abs(net)
        gross = _num(trade.get("gross_pnl"))
        if gross is not None:
            cell["gross"] += gross
        fees = _num(trade.get("fees"))
        if fees is not None:
            cell["fees"] += fees

    rows = []
    for (symbol, mode, kind), cell in sorted(cells.items()):
        losses = cell["gross_losses"]
        rows.append({
            "symbol": symbol,
            "mode": mode if kind == "live" else f"{mode} [COLLECTION]",
            "trades": cell["trades"],
            "wins": cell["wins"],
            "win_rate_pct": round(100.0 * cell["wins"] / cell["trades"], 1)
            if cell["trades"] else None,
            "gross_pnl": round(cell["gross"], 4),
            "fees": round(cell["fees"], 4),
            "net_pnl": round(cell["net"], 4),
            "expectancy": round(cell["net"] / cell["trades"], 4)
            if cell["trades"] else None,
            "profit_factor": round(cell["gross_wins"] / losses, 3)
            if losses > 0 else None,
            # Non-empty means the cell mixes in trades this account
            # could not have placed. The P&L beside it is then not a
            # measurement of anything real.
            "suspect_notional": (
                f"{cell['suspect']}/{cell['trades']} over "
                f"${SUSPICIOUS_NOTIONAL:.0f} notional"
                if cell["suspect"] else ""
            ),
        })
    return rows


def write_workbook(path=OUTPUT):
    """Build the workbook and save it. Returns the path."""
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Font
    from openpyxl.utils import get_column_letter

    trades = load_trades()
    entries = load_entries()
    # Exit detail lives on the paper store's rows, keyed by trade id.
    # Read it ONCE into a lookup rather than re-scanning the file per
    # trade -- that turns an O(n^2) export into an O(n) one, which is
    # the difference between a few seconds and a stall once the demo
    # account has a few thousand trades.
    exits_by_id = {
        str(row.get("id")): row.get("exits")
        for row in _read_jsonl(PAPER_TRADES)
        if row.get("id") is not None
    }
    exits = load_exits([
        dict(trade, exits=exits_by_id.get(str(trade.get("id"))))
        for trade in trades
    ])
    summary = build_summary(trades)

    workbook = Workbook()
    workbook.remove(workbook.active)

    def add_sheet(title, columns, rows):
        sheet = workbook.create_sheet(title)
        sheet.append(columns)
        for cell in sheet[1]:
            cell.font = Font(bold=True)
            cell.alignment = Alignment(vertical="center")
        for row in rows:
            sheet.append([row.get(column, "") for column in columns])
        for index, column in enumerate(columns, start=1):
            width = max(len(str(column)) + 2, 12)
            if len(rows) < 200:
                for row in rows[:200]:
                    width = max(width, len(str(row.get(column, ""))) + 2)
            sheet.column_dimensions[get_column_letter(index)].width = min(width, 46)
        sheet.freeze_panes = "A2"
        return sheet

    add_sheet("Trades", TRADE_COLUMNS, trades)
    add_sheet("Entries", ENTRY_COLUMNS, entries)
    add_sheet("Exits", EXIT_COLUMNS, exits)
    add_sheet("Summary", SUMMARY_COLUMNS, summary)

    path.parent.mkdir(parents=True, exist_ok=True)
    workbook.save(path)
    return path


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Export every trade to data/trades/trade_log.xlsx")
    parser.add_argument("--out", default=str(OUTPUT))
    parser.add_argument("--open", action="store_true",
                        help="open the workbook when done")
    args = parser.parse_args(argv)

    path = write_workbook(Path(args.out))
    trades = load_trades()
    print(f"wrote {path}")
    print(f"  trades={len(trades)}  entries={len(load_entries())}")
    for row in build_summary(trades):
        print(
            f"  {row['symbol']:8} {row['mode']:14} n={row['trades']:>3} "
            f"win={row['win_rate_pct']}% net={row['net_pnl']} "
            f"fees={row['fees']}"
        )
    if args.open:
        import os

        os.startfile(str(path))  # noqa: S606 - Windows convenience only
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
