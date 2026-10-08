"""Export pipeline for trade and performance reports.

Provides Excel (openpyxl) and PDF (reportlab) export for paper-trading
trade records and account snapshots.  All functions accept plain dicts
or lists-of-dicts so they can be used independently of the live app.

Storage convention
------------------
Trades are persisted as JSONL in ``data/trades/<symbol>.jsonl`` where
each line is a ``PaperPosition.to_dict()`` payload.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Data loading helpers
# ---------------------------------------------------------------------------

TRADE_FIELDS: List[str] = [
    "id",
    "symbol",
    "side",
    "quantity",
    "entry_price",
    "exit_price",
    "stop_loss",
    "take_profit",
    "leverage",
    "strategy",
    "timeframe",
    "status",
    "realized_pnl",
    "fees",
    "opened_at",
    "closed_at",
    "close_reason",
]

SNAPSHOT_FIELDS: List[str] = [
    "timestamp",
    "balance",
    "equity",
    "available_margin",
    "unrealized_pnl",
    "realized_pnl",
    "open_positions",
]


def load_trades_from_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Load trade dicts from a JSONL file.

    Each line must be a valid JSON object.  Malformed lines are logged
    and skipped.
    """
    trades: List[Dict[str, Any]] = []
    if not path.is_file():
        logger.warning("Trade file not found: %s", path)
        return trades
    with open(path, "r", encoding="utf-8") as fh:
        for lineno, raw in enumerate(fh, start=1):
            raw = raw.strip()
            if not raw:
                continue
            try:
                trades.append(json.loads(raw))
            except json.JSONDecodeError:
                logger.warning("Skipping malformed JSON at %s:%d", path, lineno)
    return trades


def load_all_trades(data_dir: Path) -> List[Dict[str, Any]]:
    """Load every JSONL file under *data_dir*/trades/."""
    trades_dir = data_dir / "trades"
    if not trades_dir.is_dir():
        return []
    all_trades: List[Dict[str, Any]] = []
    for jsonl_file in sorted(trades_dir.glob("*.jsonl")):
        all_trades.extend(load_trades_from_jsonl(jsonl_file))
    return all_trades


def load_snapshots_from_jsonl(path: Path) -> List[Dict[str, Any]]:
    """Load account-snapshot dicts from a JSONL file."""
    snapshots: List[Dict[str, Any]] = []
    if not path.is_file():
        return snapshots
    with open(path, "r", encoding="utf-8") as fh:
        for raw in fh:
            raw = raw.strip()
            if raw:
                try:
                    snapshots.append(json.loads(raw))
                except json.JSONDecodeError:
                    continue
    return snapshots


# ---------------------------------------------------------------------------
# Excel export (openpyxl)
# ---------------------------------------------------------------------------


def _apply_header_style(ws: Any, columns: Sequence[str]) -> None:
    """Bold white-on-dark header row for an openpyxl worksheet."""
    from openpyxl.styles import Alignment, Font, PatternFill

    header_fill = PatternFill(start_color="2F5496", end_color="2F5496", fill_type="solid")
    header_font = Font(bold=True, color="FFFFFF", size=11)
    center = Alignment(horizontal="center", vertical="center")

    for col_idx, name in enumerate(columns, start=1):
        cell = ws.cell(row=1, column=col_idx, value=name)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = center


def _auto_fit_columns(ws: Any, columns: Sequence[str], min_width: int = 10, max_width: int = 30) -> None:
    """Set column widths based on header length, clamped to [min_width, max_width]."""
    for col_idx, name in enumerate(columns, start=1):
        width = max(min_width, min(len(str(name)) + 4, max_width))
        ws.column_dimensions[ws.cell(row=1, column=col_idx).column_letter].width = width


def export_trades_to_excel(
    trades: List[Dict[str, Any]],
    output_path: Path,
    fields: Optional[List[str]] = None,
) -> Path:
    """Write a list of trade dicts to an Excel workbook.

    Parameters
    ----------
    trades:
        Each dict should contain keys matching *fields*.
    output_path:
        Destination ``.xlsx`` file.
    fields:
        Column names to include.  Defaults to ``TRADE_FIELDS``.

    Returns
    -------
    Path
        The written file path.
    """
    from openpyxl import Workbook

    cols = fields or TRADE_FIELDS
    wb = Workbook()
    ws = wb.active
    ws.title = "Trades"

    # Header
    for col_idx, name in enumerate(cols, start=1):
        ws.cell(row=1, column=col_idx, value=name)
    _apply_header_style(ws, cols)
    _auto_fit_columns(ws, cols)

    # Rows
    for row_idx, trade in enumerate(trades, start=2):
        for col_idx, key in enumerate(cols, start=1):
            value = trade.get(key, "")
            # Flatten nested structures for spreadsheet compatibility
            if isinstance(value, (dict, list)):
                value = json.dumps(value, default=str)
            ws.cell(row=row_idx, column=col_idx, value=value)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    logger.info("Exported %d trades to %s", len(trades), output_path)
    return output_path


def export_snapshots_to_excel(
    snapshots: List[Dict[str, Any]],
    output_path: Path,
    fields: Optional[List[str]] = None,
) -> Path:
    """Write account-snapshot dicts to an Excel workbook."""
    from openpyxl import Workbook

    cols = fields or SNAPSHOT_FIELDS
    wb = Workbook()
    ws = wb.active
    ws.title = "Account Snapshots"

    for col_idx, name in enumerate(cols, start=1):
        ws.cell(row=1, column=col_idx, value=name)
    _apply_header_style(ws, cols)
    _auto_fit_columns(ws, cols)

    for row_idx, snap in enumerate(snapshots, start=2):
        for col_idx, key in enumerate(cols, start=1):
            ws.cell(row=row_idx, column=col_idx, value=snap.get(key, ""))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    logger.info("Exported %d snapshots to %s", len(snapshots), output_path)
    return output_path


def export_summary_to_excel(
    trades: List[Dict[str, Any]],
    output_path: Path,
) -> Path:
    """Generate a summary sheet with aggregate statistics.

    Computes total trades, win rate, total PnL, average PnL,
    max drawdown proxy, and per-symbol breakdown.
    """
    from openpyxl import Workbook
    from openpyxl.styles import Font

    closed = [t for t in trades if t.get("status") == "CLOSED"]
    wins = [t for t in closed if (t.get("realized_pnl") or 0) > 0]
    losses = [t for t in closed if (t.get("realized_pnl") or 0) <= 0]
    total_pnl = sum(t.get("realized_pnl", 0) for t in closed)
    total_fees = sum(t.get("fees", 0) for t in closed)
    net_pnl = total_pnl - total_fees
    win_rate = len(wins) / len(closed) if closed else 0.0
    avg_pnl = total_pnl / len(closed) if closed else 0.0

    # Per-symbol breakdown
    symbols: Dict[str, List[Dict[str, Any]]] = {}
    for t in closed:
        sym = t.get("symbol", "UNKNOWN")
        symbols.setdefault(sym, []).append(t)

    wb = Workbook()
    ws = wb.active
    ws.title = "Summary"
    bold = Font(bold=True)

    rows = [
        ("Total Trades", len(closed)),
        ("Winning Trades", len(wins)),
        ("Losing Trades", len(losses)),
        ("Win Rate", f"{win_rate:.2%}"),
        ("Gross PnL", round(total_pnl, 4)),
        ("Total Fees", round(total_fees, 4)),
        ("Net PnL", round(net_pnl, 4)),
        ("Average PnL / Trade", round(avg_pnl, 4)),
    ]

    for i, (label, value) in enumerate(rows, start=1):
        cell_label = ws.cell(row=i, column=1, value=label)
        cell_label.font = bold
        ws.cell(row=i, column=2, value=value)
    ws.column_dimensions["A"].width = 24
    ws.column_dimensions["B"].width = 18

    # Symbol breakdown starting after a blank row
    start_row = len(rows) + 3
    ws.cell(row=start_row, column=1, value="Symbol").font = bold
    ws.cell(row=start_row, column=2, value="Trades").font = bold
    ws.cell(row=start_row, column=3, value="Wins").font = bold
    ws.cell(row=start_row, column=4, value="Losses").font = bold
    ws.cell(row=start_row, column=5, value="Net PnL").font = bold

    for offset, (sym, sym_trades) in enumerate(sorted(symbols.items()), start=1):
        r = start_row + offset
        sym_wins = [t for t in sym_trades if (t.get("realized_pnl") or 0) > 0]
        sym_pnl = sum(t.get("realized_pnl", 0) for t in sym_trades)
        ws.cell(row=r, column=1, value=sym)
        ws.cell(row=r, column=2, value=len(sym_trades))
        ws.cell(row=r, column=3, value=len(sym_wins))
        ws.cell(row=r, column=4, value=len(sym_trades) - len(sym_wins))
        ws.cell(row=r, column=5, value=round(sym_pnl, 4))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    wb.save(str(output_path))
    logger.info("Exported summary to %s", output_path)
    return output_path


# ---------------------------------------------------------------------------
# PDF export (reportlab)
# ---------------------------------------------------------------------------


def _build_table_data(
    records: List[Dict[str, Any]],
    fields: List[str],
) -> List[List[Any]]:
    """Convert list-of-dicts into a 2-D table with header row."""
    rows: List[List[Any]] = [list(fields)]
    for rec in records:
        row: List[Any] = []
        for key in fields:
            val = rec.get(key, "")
            if isinstance(val, float):
                val = round(val, 4)
            elif isinstance(val, (dict, list)):
                val = json.dumps(val, default=str)
            row.append(val if val is not None else "")
        rows.append(row)
    return rows


def export_trades_to_pdf(
    trades: List[Dict[str, Any]],
    output_path: Path,
    fields: Optional[List[str]] = None,
    title: str = "Aegis Trade Report",
) -> Path:
    """Write trade records to a PDF document using reportlab.

    Produces a landscape-oriented table with alternating row colours.
    Long tables automatically split across pages.
    """
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    cols = fields or TRADE_FIELDS
    table_data = _build_table_data(trades, cols)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(output_path),
        pagesize=landscape(A4),
        leftMargin=36,
        rightMargin=36,
        topMargin=36,
        bottomMargin=36,
    )
    styles = getSampleStyleSheet()
    elements: list = [
        Paragraph(title, styles["Title"]),
        Spacer(1, 12),
        Paragraph(f"Total records: {len(trades)}", styles["Normal"]),
        Spacer(1, 12),
    ]

    if not table_data or len(table_data) < 2:
        elements.append(Paragraph("No trade data available.", styles["Normal"]))
    else:
        # Calculate column widths proportionally
        page_width = landscape(A4)[0] - 72  # minus margins
        col_width = page_width / len(cols)
        col_widths = [col_width] * len(cols)

        tbl = Table(table_data, colWidths=col_widths, repeatRows=1)
        style_cmds = [
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F5496")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
            ("FONTSIZE", (0, 0), (-1, -1), 7),
            ("ALIGN", (0, 0), (-1, 0), "CENTER"),
            ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]
        # Alternating row colours
        for row_idx in range(1, len(table_data)):
            if row_idx % 2 == 0:
                style_cmds.append(
                    ("BACKGROUND", (0, row_idx), (-1, row_idx), colors.HexColor("#D6E4F0"))
                )
        tbl.setStyle(TableStyle(style_cmds))
        elements.append(tbl)

    doc.build(elements)
    logger.info("Exported %d trades to PDF: %s", len(trades), output_path)
    return output_path


def export_summary_to_pdf(
    trades: List[Dict[str, Any]],
    output_path: Path,
    title: str = "Aegis Performance Summary",
) -> Path:
    """Generate a PDF summary report with aggregate statistics."""
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet
    from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

    closed = [t for t in trades if t.get("status") == "CLOSED"]
    wins = [t for t in closed if (t.get("realized_pnl") or 0) > 0]
    total_pnl = sum(t.get("realized_pnl", 0) for t in closed)
    total_fees = sum(t.get("fees", 0) for t in closed)
    win_rate = len(wins) / len(closed) if closed else 0.0

    output_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(str(output_path), pagesize=A4)
    styles = getSampleStyleSheet()

    elements: list = [
        Paragraph(title, styles["Title"]),
        Spacer(1, 18),
    ]

    stats_data = [
        ["Metric", "Value"],
        ["Total Closed Trades", str(len(closed))],
        ["Winning Trades", str(len(wins))],
        ["Losing Trades", str(len(closed) - len(wins))],
        ["Win Rate", f"{win_rate:.2%}"],
        ["Gross PnL", f"{total_pnl:.4f}"],
        ["Total Fees", f"{total_fees:.4f}"],
        ["Net PnL", f"{total_pnl - total_fees:.4f}"],
    ]

    tbl = Table(stats_data, colWidths=[200, 150])
    tbl.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#2F5496")),
                ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
                ("FONTNAME", (0, 0), (-1, 0), "Helvetica-Bold"),
                ("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                ("ALIGN", (1, 0), (1, -1), "RIGHT"),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    elements.append(tbl)

    doc.build(elements)
    logger.info("Exported summary PDF: %s", output_path)
    return output_path


# ---------------------------------------------------------------------------
# Convenience CLI entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")

    workspace = Path(__file__).resolve().parent.parent
    data_dir = workspace / "data"
    out_dir = workspace / "data" / "reports"

    trades = load_all_trades(data_dir)
    if not trades:
        print("No trade data found in", data_dir / "trades")
        sys.exit(0)

    excel_path = out_dir / "trades_export.xlsx"
    pdf_path = out_dir / "trades_export.pdf"
    summary_xlsx = out_dir / "summary.xlsx"
    summary_pdf = out_dir / "summary.pdf"

    export_trades_to_excel(trades, excel_path)
    export_trades_to_pdf(trades, pdf_path)
    export_summary_to_excel(trades, summary_xlsx)
    export_summary_to_pdf(trades, summary_pdf)

    print(f"Exported {len(trades)} trades:")
    print(f"  Excel:   {excel_path}")
    print(f"  PDF:     {pdf_path}")
    print(f"  Summary: {summary_xlsx}, {summary_pdf}")