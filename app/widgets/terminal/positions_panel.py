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

        header.setSectionResizeMode(

            QHeaderView.Stretch

        )

        self.table.verticalHeader().hide()

        self.table.setEditTriggers(

            QTableWidget.NoEditTriggers

        )

        self.table.setSelectionMode(

            QTableWidget.NoSelection

        )

        root.addWidget(self.table)

    def update_positions(

        self,

        positions,

    ):

        self.table.setRowCount(

            len(positions)

        )

        for r, p in enumerate(positions):

            self.table.setItem(

                r,

                0,

                QTableWidgetItem(

                    p["symbol"]

                ),

            )

            self.table.setItem(

                r,

                1,

                QTableWidgetItem(

                    p["side"]

                ),

            )

            self.table.setItem(

                r,

                2,

                QTableWidgetItem(

                    str(

                        p["qty"]

                    )

                ),

            )

            self.table.setItem(

                r,

                3,

                QTableWidgetItem(

                    str(

                        p["entry"]

                    )

                ),

            )

            self.table.setItem(

                r,

                4,

                QTableWidgetItem(

                    str(

                        p["pnl"]

                    )

                ),

            )