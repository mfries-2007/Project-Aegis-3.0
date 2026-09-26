from PySide6.QtCore import Qt

from ui import theme as ui_theme

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QGridLayout,
)

from app.services.uptime_snapshot import (
    format_duration,
    snapshot,
)


class UptimePanel(QWidget):
    """Keepalive/uptime dashboard (docs/DATA_ACCRUAL_PLAN.md lever 1).

    Four lines the operator asked for: app heartbeat age (with the
    stale flag), watchdog relaunches today, learning rows accrued
    today, and the current session's runtime clock. Rendered from
    app.services.uptime_snapshot — the single owner of the evidence —
    on every terminal refresh; fail-open (missing artifacts show "—").
    """

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("UPTIME — keepalive / accrual")

        title.setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("text")
        )

        layout.addWidget(title)

        self.grid = QGridLayout()

        self.grid.setHorizontalSpacing(12)

        layout.addLayout(self.grid)

        self.value_labels = {}

        rows = [
            ("heartbeat", "Heartbeat age"),
            ("session", "Session runtime"),
            ("relaunches", "Relaunches today"),
            ("rows", "Rows today"),
        ]

        for i, (key, caption) in enumerate(rows):

            caption_label = QLabel(caption)

            caption_label.setStyleSheet(
                "color:%s;font-size:12px;" % ui_theme.theme().color("muted")
            )

            value_label = QLabel("—")

            value_label.setStyleSheet(
                "font-size:15px;font-weight:bold;color:%s;"
                % ui_theme.theme().color("text")
            )

            self.grid.addWidget(caption_label, i, 0)

            self.grid.addWidget(value_label, i, 1)

            self.value_labels[key] = value_label

    def update_snapshot(self, snap=None):

        snap = snap or snapshot()

        heart = snap["heartbeat"]

        if heart["seconds_since_beat"] is None:

            self.value_labels["heartbeat"].setText("no heartbeat")

        else:

            age = format_duration(heart["seconds_since_beat"])

            self.value_labels["heartbeat"].setText(
                age + ("  (STALE)" if heart["stale"] else "")
            )

        color = (
            ui_theme.theme().color("loss")
            if heart["stale"]
            else ui_theme.theme().color("win")
        )

        self.value_labels["heartbeat"].setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;" % color
        )

        self.value_labels["session"].setText(
            format_duration(heart["session_seconds"])
        )

        self.value_labels["relaunches"].setText(
            str(snap["relaunches_today"])
        )

        self.value_labels["rows"].setText(str(snap["rows_today"]))

    def paintEvent(self, event):

        self.update_snapshot()

        super().paintEvent(event)
