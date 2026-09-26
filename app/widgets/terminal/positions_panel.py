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

            self.table.setRowCount(0)

            return

        if not isinstance(positions, list):

            positions = [positions]

        self.table.setRowCount(len(positions))

        for row, pos in enumerate(positions):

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

            self.table.setItem(
                row,
                0,
                QTableWidgetItem(str(symbol))
            )

            side_text = str(side).upper()
            side_item = QTableWidgetItem(str(side))
            # theme().color() returns a hex string (QSS-oriented); the
            # Qt foreground brush needs a real QColor.
            side_item.setForeground(
                QColor(ui_theme.theme().color(
                    "win" if side_text in ("BUY", "LONG")
                    else "loss" if side_text in ("SELL", "SHORT")
                    else "neutral"
                ))
            )
            self.table.setItem(row, 1, side_item)

            self.table.setItem(
                row,
                2,
                QTableWidgetItem(f"{qty:g}")
            )

            self.table.setItem(
                row,
                3,
                QTableWidgetItem(f"{entry:,.2f}")
            )

            pnl_item = QTableWidgetItem(
                f"{'+' if pnl >= 0 else ''}{pnl:,.2f}"
            )
            pnl_item.setForeground(
                QColor(ui_theme.theme().color(
                    "win" if pnl > 0
                    else "loss" if pnl < 0
                    else "neutral"
                ))
            )

            self.table.setItem(
                row,
                5,
                QTableWidgetItem(str(_get("source", "")))
            )
            self.table.setItem(row, 4, pnl_item)