"""
AEGIS AI Decision Panel
"""

from PySide6.QtCore import Qt
from ui import theme as ui_theme
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QFrame,
    QProgressBar,
)


class InfoRow(QFrame):

    def __init__(self, title):

        super().__init__()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 4, 6, 4)

        self.title = QLabel(title)
        self.title.setStyleSheet(
            "color:%s;font-size:11px;"
            % ui_theme.theme().color("text_dim")
        )

        self.value = QLabel("--")
        self.value.setStyleSheet(
            "color:%s;font-size:13px;font-weight:bold;"
            "font-family:%s;"
            % (
                ui_theme.theme().color("text"),
                ui_theme.NUMERIC_FONT_FAMILY,
            )
        )

        layout.addWidget(self.title)
        layout.addWidget(self.value)

    def setValue(self, value):
        self.value.setText(str(value))


class AIPanel(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)
        layout.setSpacing(8)

        title = QLabel("AI DECISION")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("text")
        )

        layout.addWidget(title)

        self.signal = InfoRow("Signal")

        self.confidence = InfoRow("Confidence")

        self.confidence_bar = QProgressBar()
        self.confidence_bar.setRange(0, 100)
        self.confidence_bar.setValue(0)
        self.confidence_bar.setTextVisible(True)

        self.confidence_bar.setStyleSheet(
            """
        QProgressBar{
            border:1px solid %s;
            border-radius:4px;
            background:%s;
            color:%s;
            height:16px;
        }

        QProgressBar::chunk{
            background:%s;
        }
        """
            % (
                ui_theme.theme().color("border"),
                ui_theme.theme().color("raised"),
                ui_theme.theme().color("text"),
                ui_theme.theme().color("win"),
            )
        )

        self.pulse = InfoRow("Market Bias")
        self.risk = InfoRow("Risk")
        self.entry = InfoRow("Entry")
        self.stop = InfoRow("Stop Loss")
        self.target = InfoRow("Take Profit")
        self.leverage = InfoRow("Leverage")

        reason_title = QLabel("Reasons")
        reason_title.setStyleSheet(
            "color:%s;font-size:11px;"
            % ui_theme.theme().color("text_dim")
        )

        self.reasons = QLabel("--")
        self.reasons.setWordWrap(True)
        self.reasons.setStyleSheet(
            "color:%s;font-size:12px;"
            % ui_theme.theme().color("text")
        )

        layout.addWidget(self.signal)

        layout.addWidget(self.confidence)
        layout.addWidget(self.confidence_bar)

        layout.addWidget(self.pulse)
        layout.addWidget(self.risk)
        layout.addWidget(self.entry)
        layout.addWidget(self.stop)
        layout.addWidget(self.target)
        layout.addWidget(self.leverage)

        layout.addWidget(reason_title)
        layout.addWidget(self.reasons)

        layout.addStretch()

    def update_panel(self, decision):

        signal = decision.side.upper()

        if signal == "LONG":
            color = ui_theme.theme().color("win")

        elif signal == "SHORT":
            color = ui_theme.theme().color("loss")

        else:
            color = ui_theme.theme().color("warn")
        self.signal.setValue(signal)
        self.signal.value.setStyleSheet(
            "color:%s;font-size:18px;font-weight:bold;"
            % color
        )

        confidence = int(decision.confidence)
        self.confidence.setValue(f"{confidence}%")
        self.confidence_bar.setValue(confidence)

        self.pulse.setValue(
            decision.recommendation
        )

        self.risk.setValue(
            decision.risk
        )

        self.entry.setValue(
            "--" if decision.entry is None else f"{decision.entry:,.2f}"
        )

        self.stop.setValue(
            "--" if decision.stop_loss is None else f"{decision.stop_loss:,.2f}"
        )

        self.target.setValue(
            "--" if decision.take_profit is None else f"{decision.take_profit:,.2f}"
        )

        self.leverage.setValue(
            getattr(decision, "leverage", "--")
        )

        text = "\n".join(
            f"✓ {reason}"
            for reason in decision.reasons
        )

        self.reasons.setText(text)
