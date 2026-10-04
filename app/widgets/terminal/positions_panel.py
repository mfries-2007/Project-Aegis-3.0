from app.widgets.terminal.table_repaint import render_rows
from PySide6.QtGui import QColor
from ui import theme as ui_theme
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
)


class PositionsPanel(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("OPEN POSITIONS")

        title.setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("text")
        )

        layout.addWidget(title)

        self.table = QTableWidget()

        self.table.setColumnCount(6)

        self.table.setHorizontalHeaderLabels([
            "Symbol",
            "Side",
            "Qty",
            "Entry",
            "PnL",
            "Source",
        ])

        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch
        )

        self.table.verticalHeader().setVisible(False)

        self.table.setAlternatingRowColors(True)

        self.table.setEditTriggers(
            QTableWidget.NoEditTriggers
        )

        layout.addWidget(self.table)

    def update_positions(self, positions):

        if positions is None:

            render_rows(self.table, [])

            return

        if not isinstance(positions, list):

            positions = [positions]

        # Compose, then paint only what changed (table_repaint). A live
        # PnL column changes on most refreshes, but the symbol, side,
        # qty and entry cells do not - rebuilding all 6 items per row
        # every 3 s was repaint churn on cells that never moved.
        theme = ui_theme.theme()
        table_rows = []
        options = []

        for pos in positions:

            def _get(key, default="--"):
                # The service feeds dict rows (symbol/side/qty/entry/
                # pnl); getattr keeps legacy object rows rendering.
                if isinstance(pos, dict):
                    return pos.get(key, default)
                return getattr(pos, key, default)

            def _num(value):
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return 0.0

            symbol = _get("symbol")
            side = _get("side")
            qty = _num(_get("qty", 0))
            entry = _num(_get("entry", 0))
            pnl = _num(_get("pnl", 0))

            table_rows.append([
                str(symbol),
                str(side),
                f"{qty:g}",
                f"{entry:,.2f}",
                f"{'+' if pnl >= 0 else ''}{pnl:,.2f}",
                str(_get("source", "")),
            ])

            side_text = str(side).upper()
            # theme().color() returns a hex string (QSS-oriented); the
            # Qt foreground brush needs a real QColor.
            side_token = (
                "win" if side_text in ("BUY", "LONG")
                else "loss" if side_text in ("SELL", "SHORT")
                else "neutral"
            )
            options.append([
                None,
                {"color": theme.color(side_token)},
                None,
                None,
                {
                    "color": theme.color(
                        "win" if pnl > 0
                        else "loss" if pnl < 0
                        else "neutral"
                    )
                },
                None,
            ])

        render_rows(self.table, table_rows, cell_options=options)