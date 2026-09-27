from PySide6.QtCore import Qt

from ui import theme as ui_theme

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QGridLayout,
)

from app.services.accrual_snapshot import snapshot


class AccrualPanel(QWidget):
    """Accrual health (2026-09-27 operator request).

    Three lines that answer "is the data-collection layer actually
    collecting?": scanner ticks today (with age of the last tick), the
    last REJECT reason (the strongest current blocker), and PAPER_SYSTEM
    rows accrued today. Rendered from app.services.accrual_snapshot —
    the single owner of the evidence — on every repaint; fail-open
    (missing artifacts show "—").
    """

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("ACCRUAL — scanner / paper rows")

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
            ("ticks", "Scanner ticks today"),
            ("reject", "Last reject"),
            ("rows", "Paper rows today"),
        ]

        for i, (key, caption) in enumerate(rows):

            caption_label = QLabel(caption)

            caption_label.setStyleSheet(
                "color:%s;font-size:12px;" % ui_theme.theme().color("muted")
            )

            value_label = QLabel("—")

            value_label.setStyleSheet(
                "font-size:14px;font-weight:bold;color:%s;"
                % ui_theme.theme().color("text")
            )

            value_label.setWordWrap(True)

            value_label.setMaximumWidth(340)

            self.grid.addWidget(caption_label, i, 0)

            self.grid.addWidget(value_label, i, 1)

            self.value_labels[key] = value_label

    def update_snapshot(self, snap=None):

        snap = snap or snapshot()

        self.value_labels["ticks"].setText(
            str(snap["ticks_today"])
        )

        reject = snap["last_reject"]

        if reject is None:

            self.value_labels["reject"].setText("—")

        else:

            why = reject["why"]

            conf = reject.get("confidence")

            detail = f"{why} (conf {conf})" if conf is not None else why

            self.value_labels["reject"].setText(detail)

        self.value_labels["rows"].setText(
            str(snap["rows_today"])
        )

    def paintEvent(self, event):

        self.update_snapshot()

        super().paintEvent(event)
