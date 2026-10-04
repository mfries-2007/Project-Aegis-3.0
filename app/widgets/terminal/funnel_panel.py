"""Decision funnel panel — "why is the scanner taking (or not taking) trades?"

Round-8 autopsy added the counters in `decision/decision_engine.py`
(FUNNEL) and the round-8 autopsy text quoted the numbers ("801 of 1,207
strategy fires died on the gate", "487 of 952 swing fires died on the
fee wall"), but those numbers only ever existed as a console print. The
question they answer — why is the scanner flat — is asked at the
terminal, so they belong on the terminal.

What the panel shows, in funnel order:

  flow   strategy_fired -> candidate_valid -> verdict_execute_grade
  kills  every `gate_*` counter, plus decided_wait / candidate_invalid

The headline is CONVERSION: fired -> execute-grade. A scanner that
fires plenty and converts nothing is a gate problem; a scanner that
fires nothing is a signal problem. Those need opposite fixes, and
before this panel there was no way to tell them apart live.
"""

from app.widgets.terminal.table_repaint import render_rows
from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from ui import theme as ui_theme
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
)

# Ordered flow stages: (counter, human label, is_positive)
# Positive rows are progress; the gate rows are deaths.
FLOW_STAGES = (
    ("strategy_fired", "Strategy fired (directional)", True),
    ("candidate_valid", "Candidate valid", True),
    ("verdict_execute_grade", "Graded EXECUTE / HIGH CONVICTION", True),
)

# Kill gates, ordered roughly by how early they bite.
KILL_GATES = (
    ("candidate_invalid", "No valid candidate"),
    ("gate_strategy_invalid_late", "Killed: strategy invalid (late)"),
    ("gate_confluence_conflict", "Killed: confluence conflict"),
    ("gate_fee_wall", "Killed: fee wall"),
    ("gate_tp_distance_floor", "Killed: TP distance floor"),
    ("gate_confluence_count", "Killed: confluence count too low"),
    ("gate_confirmations", "Killed: trigger/volume/MTF confirmations"),
    ("decided_wait", "Decided WAIT"),
)


class FunnelPanel(QWidget):
    """Live funnel counts + per-refresh delta, so a stall is visible."""

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("DECISION FUNNEL — why the scanner is / isn't trading")
        title.setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("text")
        )
        layout.addWidget(title)

        self.headline = QLabel("--")
        self.headline.setStyleSheet(
            "font-size:12px;color:%s;" % ui_theme.theme().color("text_dim")
        )
        layout.addWidget(self.headline)

        self.table = QTableWidget()
        self.table.setColumnCount(3)
        self.table.setHorizontalHeaderLabels(["Stage / Gate", "Total", "Last"])
        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.setMaximumHeight(240)
        layout.addWidget(self.table)

        self._previous = {}

    def update_funnel(self, snapshot):
        """Cumulative snapshot from the decision engine.

        `snapshot` is cumulative since process start; the "Last"
        column is the delta since the previous refresh, which is what
        makes a live stall obvious (all zeros on every row).
        """
        snapshot = dict(snapshot or {})
        delta = {}
        for key, total in snapshot.items():
            delta[key] = max(0, int(total) - int(self._previous.get(key, 0)))
        self._previous = snapshot

        fired = int(snapshot.get("strategy_fired", 0))
        executed = int(snapshot.get("verdict_execute_grade", 0))

        if fired:
            rate = 100.0 * executed / fired
            verdict = (
                "SIGNAL problem: strategies are not firing"
                if fired == 0
                else (
                    "GATE problem: firing but not converting"
                    if rate < 25.0
                    else "converting"
                )
            )
            self.headline.setText(
                f"fired {fired} -> execute-grade {executed} "
                f"({rate:.1f}% conversion) - {verdict}"
            )
        else:
            self.headline.setText(
                "no directional strategy fire yet on this symbol"
            )
        self.headline.setStyleSheet(
            "font-size:12px;color:%s;"
            % ui_theme.theme().color(
                "text_dim" if fired and executed else "warn"
                if fired
                else "text_dim"
            )
        )

        rows = [(label, key, True) for key, label, _ in FLOW_STAGES]
        rows += [(label, key, False) for key, label in KILL_GATES]

        # Compose, then paint only what changed (table_repaint). This
        # panel is refreshed every 3 s and its counters move rarely, so
        # rebuilding every cell unconditionally was repaint churn for
        # nothing.
        table_rows = []
        options = []
        theme = ui_theme.theme()

        for label, key, positive in rows:
            total = int(snapshot.get(key, 0))
            last = delta.get(key, 0)

            table_rows.append([label, str(total), str(last)])

            row_options = [
                {"color": theme.color("text" if positive else "text_dim")},
                {}, {},
            ]
            for c, value in ((1, total), (2, last)):
                if positive and value:
                    token = "win"
                elif not positive and value and c == 1:
                    token = "loss"
                else:
                    token = "text_dim"
                row_options[c] = {
                    "align": Qt.AlignCenter,
                    "color": theme.color(token),
                }
            options.append(row_options)

        render_rows(self.table, table_rows, cell_options=options)