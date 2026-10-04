from app.widgets.terminal.table_repaint import render_rows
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

        self.table.setColumnCount(8)

        self.table.setHorizontalHeaderLabels([
            "Strategy",
            "Rests",
            "Fills",
            "Timeout",
            "Fill Rate",
            "Slippage",
            "Rest s",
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

        # Compose the cells first, then paint only what changed. This
        # panel is fed every 3 s refresh and almost never changes, so
        # rebuilding 8 items per row unconditionally was pure repaint
        # churn (see table_repaint for the measurement).
        table_rows = []
        colours = []
        aligns = []

        for row in rows:

            slip = row.get("mean_slippage")
            rest_s = row.get("mean_rest_seconds")
            table_rows.append([
                str(row.get("strategy", "unknown")),
                str(row.get("placed", 0)),
                str(row.get("filled", 0)),
                str(row.get("timeout", 0)),
                (
                    f"{row['fill_rate_pct']:.0f}%"
                    if row.get("fill_rate_pct") is not None
                    else "--"
                ),
                (
                    f"{slip:+.4f}" if slip is not None else "--"
                ),
                (
                    f"{rest_s:,.0f}" if rest_s is not None else "--"
                ),
                str(row.get("verdict", "--")),
            ])

            # Gate verdict: PASS green, FAIL red, COLLECTING dim
            # (sample too small to judge).
            verdict = row.get("verdict")
            if verdict == "PASS":
                token = "win"
            elif verdict == "FAIL":
                token = "loss"
            else:
                token = "text_dim"
            row_colours = [None] * 8
            row_colours[7] = ui_theme.theme().color(token)
            colours.append(row_colours)

            row_aligns = [None] * 8
            for index in (4, 5, 6, 7):
                row_aligns[index] = Qt.AlignCenter
            aligns.append(row_aligns)

        options = []
        for r in range(len(table_rows)):
            row = []
            for c in range(len(table_rows[r])):
                entry = {}
                if colours[r][c]:
                    entry["color"] = colours[r][c]
                if aligns[r][c] is not None:
                    entry["align"] = aligns[r][c]
                row.append(entry)
            options.append(row)

        render_rows(self.table, table_rows, cell_options=options)
