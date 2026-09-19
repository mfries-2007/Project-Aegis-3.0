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
            "Size",
            "Entry",
            "Mark",
            "PnL %",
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

            symbol = getattr(pos, "symbol", "--")
            side = getattr(pos, "side", "--")
            size = getattr(pos, "size", 0)
            entry = getattr(pos, "entry_price", 0)
            mark = getattr(pos, "mark_price", 0)
            pnl = getattr(pos, "pnl_percent", 0)

            self.table.setItem(
                row,
                0,
                QTableWidgetItem(str(symbol))
            )

            self.table.setItem(
                row,
                1,
                QTableWidgetItem(str(side))
            )

            self.table.setItem(
                row,
                2,
                QTableWidgetItem(f"{size}")
            )

            self.table.setItem(
                row,
                3,
                QTableWidgetItem(f"{entry:.2f}")
            )

            self.table.setItem(
                row,
                4,
                QTableWidgetItem(f"{mark:.2f}")
            )

            self.table.setItem(
                row,
                5,
                QTableWidgetItem(f"{pnl:.2f}")
            )