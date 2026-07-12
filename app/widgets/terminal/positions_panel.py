"""
Open Positions Panel
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QVBoxLayout,
    QTableWidget,
    QHeaderView,
    QTableWidgetItem,
)


class PositionsPanel(QWidget):

    def __init__(self):

        super().__init__()

        root = QVBoxLayout(self)

        title = QLabel("OPEN POSITIONS")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("""
        font-size:14px;
        font-weight:bold;
        """)

        root.addWidget(title)

        self.table = QTableWidget()
        self.table.setColumnCount(5)
        self.table.setHorizontalHeaderLabels(
            [
                "Symbol",
                "Side",
                "Qty",
                "Entry",
                "PnL",
            ]
        )

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Stretch)

        self.table.verticalHeader().hide()
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.NoSelection)

        root.addWidget(self.table)

    def update_positions(self, positions):

        if positions is None:
            positions = []

        self.table.setRowCount(len(positions))

        for row, p in enumerate(positions):

            symbol = p.get("product_symbol", p.get("symbol", "-"))
            side = p.get("side", "-")
            qty = p.get("size", p.get("qty", 0))
            entry = p.get("entry_price", p.get("entry", 0))
            pnl = p.get("unrealized_pnl", p.get("pnl", 0))

            self.table.setItem(
                row,
                0,
                QTableWidgetItem(str(symbol)),
            )

            self.table.setItem(
                row,
                1,
                QTableWidgetItem(str(side)),
            )

            self.table.setItem(
                row,
                2,
                QTableWidgetItem(str(qty)),
            )

            self.table.setItem(
                row,
                3,
                QTableWidgetItem(f"{float(entry):,.2f}"),
            )

            self.table.setItem(
                row,
                4,
                QTableWidgetItem(f"{float(pnl):,.2f}"),
            )