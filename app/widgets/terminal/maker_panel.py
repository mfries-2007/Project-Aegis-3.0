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


class MakerTrialPanel(QWidget):
    """Maker-entry trial evidence (docs/MAKER_ENTRY_EXPERIMENT.md).

    One row per strategy: rests placed, fills, the timeout/crossed
    outcomes, fill rate against the pre-registered >=50% gate, and the
    gate verdict. Sourced from the trial's event file via
    decision.maker_evidence — the same aggregation the report tool
    prints, so the panel and the report can never disagree.
    """

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("MAKER TRIAL — fill rate / adverse selection")

        title.setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("text")
        )

        layout.addWidget(title)

        self.table = QTableWidget()

        self.table.setColumnCount(6)

        self.table.setHorizontalHeaderLabels([
            "Strategy",
            "Rests",
            "Fills",
            "Timeout",
            "Fill Rate",
            "Gate",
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

    def update_report(self, rows):

        rows = rows or []

        self.table.setRowCount(len(rows))

        for r, row in enumerate(rows):

            values = [
                str(row.get("strategy", "unknown")),
                str(row.get("placed", 0)),
                str(row.get("filled", 0)),
                str(row.get("timeout", 0)),
                (
                    f"{row['fill_rate_pct']:.0f}%"
                    if row.get("fill_rate_pct") is not None
                    else "--"
                ),
                str(row.get("verdict", "--")),
            ]

            for c, text in enumerate(values):

                item = QTableWidgetItem(text)

                if c == 5:
                    # Gate verdict: PASS green, FAIL red, COLLECTING
                    # dim (sample too small to judge).
                    item.setTextAlignment(Qt.AlignCenter)
                    verdict = row.get("verdict")
                    if verdict == "PASS":
                        token = "win"
                    elif verdict == "FAIL":
                        token = "loss"
                    else:
                        token = "text_dim"
                    item.setForeground(
                        QColor(ui_theme.theme().color(token))
                    )
                elif c == 4 and row.get("fill_rate_pct") is not None:
                    item.setTextAlignment(Qt.AlignCenter)

                self.table.setItem(r, c, item)
