"""Recently closed trades — PnL, size, and when they closed.

Placed in the slot the open-positions table vacated (2026-02 request:
positions move to the left column; this takes the right). The point is
that an open position tells you where you are, and a closed one tells
you what just happened — and on a fee-constrained book the second
question is the one that actually changes behaviour.

Reads the paper trade ledger, which records every opened position and
stamps `closed_at` / `realized_pnl` on the ones that finished. Newest
first, so the top row is always "what just happened".

The realized PnL shown is NET of fees (PaperTradeStorage records it
that way), which is deliberate: a gross number on a 0.118% round trip
would flatter every row.
"""

from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from ui import theme as ui_theme
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
)

# How many rows to keep. The panel is a status readout, not a ledger —
# the full history lives in the journal and in EXPORT XLSX.
MAX_ROWS = 40


class ClosedTradesPanel(QWidget):
    """Newest-first table of recently closed trades."""

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("RECENTLY CLOSED — net PnL after fees")
        title.setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("text")
        )
        layout.addWidget(title)

        self.table = QTableWidget()
        self.table.setColumnCount(6)
        self.table.setHorizontalHeaderLabels([
            "Closed",
            "Symbol",
            "Side",
            "Size",
            "Net PnL",
            "Reason",
        ])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        layout.addWidget(self.table)

        self.status = QLabel("no closed trades yet")
        self.status.setStyleSheet(
            "color:%s;font-size:11px;" % ui_theme.theme().color("text_dim")
        )
        layout.addWidget(self.status)

    def update_closed(self, trades, mode=None):
        """Render recently closed trades.

        `mode` names the execution mode these trades belong to
        ("PAPER"/"DEMO"). It is shown in the header because the
        numbers alone cannot say which book they came from, and that
        ambiguity is what made demo and paper look contradictory.

        An empty `trades` with a set `mode` means "this mode genuinely
        has no closed trades yet" and is rendered as such -- it never
        means "show me the other mode's rows instead".
        """
        trades = list(trades or [])
        self.mode = mode
        if not trades:
            self.table.setRowCount(0)
            self.status.setText(
                f"no closed {mode} trades yet" if mode
                else "no closed trades yet"
            )
            return

        rows = trades[:MAX_ROWS]
        self.table.setRowCount(len(rows))

        for r, trade in enumerate(rows):
            closed_at = str(trade.get("closed_at") or "")
            # Trim to minute precision: seconds are noise at a glance.
            stamp = closed_at[:16].replace("T", " ") if closed_at else "--"

            pnl = trade.get("realized_pnl")
            if pnl is None:
                pnl = trade.get("pnl")
            try:
                pnl = float(pnl)
            except (TypeError, ValueError):
                pnl = None

            side = str(trade.get("side") or "").upper()
            values = [
                stamp,
                str(trade.get("symbol") or "?"),
                side,
                _size(trade),
                ("+" if (pnl or 0) > 0 else "") + f"{pnl:,.4f}"
                if pnl is not None else "--",
                str(trade.get("close_reason") or "--"),
            ]

            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                if c == 4 and pnl is not None:
                    item.setForeground(
                        QColor(ui_theme.theme().color(
                            "win" if pnl > 0 else "loss" if pnl < 0
                            else "text_dim"
                        ))
                    )
                elif c in (1, 2, 3, 5):
                    item.setTextAlignment(Qt.AlignCenter)
                    item.setForeground(
                        QColor(ui_theme.theme().color("text_dim"))
                    )
                self.table.setItem(r, c, item)

        total = sum(
            float(t.get("realized_pnl") or 0.0)
            for t in trades
            if t.get("realized_pnl") is not None
        )
        scope = f"{mode} " if mode else ""
        self.status.setText(
            f"{scope}{len(rows)} shown of {len(trades)} closed   |   "
            f"net across shown: {total:+,.4f}"
        )


def _size(trade):
    """Size in lots where the ledger carries a quantity.

    Lot size differs per instrument (BTC 0.001, ETH 0.01), so a raw
    quantity is unreadable across symbols — "0.001 BTC" and "0.01 ETH"
    are very different trades. Convert to lots.
    """
    quantity = trade.get("quantity")
    if quantity is None:
        return "--"
    try:
        from config.instruments import lots_for_quantity

        lots = int(lots_for_quantity(trade.get("symbol"), float(quantity)))
        return f"{lots}"
    except Exception:  # noqa: BLE001 - a size cell must never break the table
        try:
            return f"{float(quantity):g}"
        except (TypeError, ValueError):
            return "--"
