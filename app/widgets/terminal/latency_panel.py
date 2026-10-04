"""Latency budget panel — is the autopilot fast enough to keep its edge?

Sits with the decision funnel because they answer the same operator
question from opposite ends: the funnel says whether a signal survived
the gates, this says whether the resulting order arrived while that
signal was still fresh.

Shows the gate verdict (OK / WARN / BREACH / UNKNOWN) and the p50/p95
decision->ack. One card, deliberately small: this is a status light,
not a report. `python -m tools.demo_autopilot_report` is the detail.
"""

from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from ui import theme as ui_theme
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QLabel,
)

# NO import of execution.latency / execution.latency_budget here, on
# purpose. app/widgets/ is not a sanctioned Phase-12 bridge
# (tests/test_execution_safety.py enforces that), and the panel is
# handed a verdict by the demo service, which is. This file is a pure
# renderer: it never reads the execution layer itself.
#
# The status tokens are duplicated as plain strings rather than
# imported for exactly that reason. They are the gate's public wire
# format, not an implementation detail; if they ever change, the
# verdict simply falls through to the dim "UNKNOWN" rendering instead
# of raising at import time in the GUI.
STATUS_OK = "OK"
STATUS_WARN = "WARN"
STATUS_BREACH = "BREACH"
STATUS_UNKNOWN = "UNKNOWN"


class LatencyPanel(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)

        title = QLabel("ORDER LATENCY — decision to exchange ack")
        title.setStyleSheet(
            "color:%s;font-size:11px;" % ui_theme.theme().color("text_dim")
        )
        layout.addWidget(title)

        row = QHBoxLayout()

        self.status = QLabel("--")
        self.status.setAlignment(Qt.AlignCenter)
        self.status.setStyleSheet("font-size:20px;font-weight:bold;")
        row.addWidget(self.status)

        self.detail = QLabel("no samples")
        self.detail.setStyleSheet(
            "color:%s;font-size:11px;" % ui_theme.theme().color("text_dim")
        )
        row.addWidget(self.detail, 1)

        layout.addLayout(row)

        self.setStyleSheet(
            """
        QFrame{
            background:%s;
            border:1px solid %s;
            border-radius:6px;
        }
        """
            % (
                ui_theme.theme().color("panel"),
                ui_theme.theme().color("border"),
            )
        )

    def update_latency(self, verdict=None):
        """Render a verdict supplied by the demo service.

        Defaults to UNKNOWN rather than reaching for the data itself:
        a missing verdict means "not measured", and rendering it as a
        healthy state would be a lie.
        """
        verdict = verdict or {
            "status": STATUS_UNKNOWN,
            "samples": 0,
            "p95_ms": None,
            "p50_ms": None,
            "budget_ms": 1000.0,
            "ok_ms": 250.0,
        }
        status = verdict.get("status", STATUS_UNKNOWN)
        self.status.setText(status if status != STATUS_UNKNOWN else "--")

        token = {
            STATUS_OK: "win",
            STATUS_WARN: "warn",
            STATUS_BREACH: "loss",
        }.get(status, "text_dim")
        self.status.setStyleSheet(
            "font-size:20px;font-weight:bold;color:%s;"
            % ui_theme.theme().color(token)
        )

        if verdict.get("samples"):
            self.detail.setText(
                f"p50 {verdict['p50_ms']:.0f}ms   "
                f"p95 {verdict['p95_ms']:.0f}ms   "
                f"budget {verdict['budget_ms']:.0f}ms   "
                f"n={verdict['samples']}"
            )
        else:
            self.detail.setText(
                "awaiting first autopilot entry (budget "
                f"{verdict.get('budget_ms', 1000.0):.0f}ms)"
            )