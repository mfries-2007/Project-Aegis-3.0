"""
AEGIS Portfolio Panel
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QVBoxLayout,
    QGridLayout,
)


class Portfolio(QWidget):

    def __init__(self):

        super().__init__()

        root = QVBoxLayout(self)

        title = QLabel("PORTFOLIO")

        title.setAlignment(Qt.AlignCenter)

        title.setStyleSheet("""
        font-size:14px;
        font-weight:bold;
        color:white;
        """)

        root.addWidget(title)

        grid = QGridLayout()

        root.addLayout(grid)

        self.labels = {}

        rows = [

            "Balance",

            "Equity",

            "Margin",

            "Open PnL",

            "Daily PnL",

        ]

        for i, row in enumerate(rows):

            name = QLabel(row)

            value = QLabel("--")

            value.setAlignment(Qt.AlignRight)

            value.setStyleSheet("""

            color:white;

            font-weight:bold;

            """)

            grid.addWidget(name, i, 0)

            grid.addWidget(value, i, 1)

            self.labels[row] = value

        root.addStretch()

    def update_data(

        self,

        balance,

        equity,

        margin,

        open_pnl,

        daily_pnl,

    ):

        self.labels["Balance"].setText(f"${balance:,.2f}")

        self.labels["Equity"].setText(f"${equity:,.2f}")

        self.labels["Margin"].setText(f"${margin:,.2f}")

        self.labels["Open PnL"].setText(f"${open_pnl:,.2f}")

        self.labels["Daily PnL"].setText(f"${daily_pnl:,.2f}")