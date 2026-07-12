"""
AEGIS AI Decision Panel
"""

from PySide6.QtCore import Qt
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
        self.title.setStyleSheet("""
        color:#888;
        font-size:11px;
        """)

        self.value = QLabel("--")
        self.value.setStyleSheet("""
        color:white;
        font-size:13px;
        font-weight:bold;
        """)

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
        title.setStyleSheet("""
        font-size:15px;
        font-weight:bold;
        color:white;
        """)

        layout.addWidget(title)

        self.signal = InfoRow("Signal")

        self.confidence = InfoRow("Confidence")

        self.confidence_bar = QProgressBar()
        self.confidence_bar.setRange(0, 100)
        self.confidence_bar.setValue(0)
        self.confidence_bar.setTextVisible(True)

        self.confidence_bar.setStyleSheet("""
        QProgressBar{
            border:1px solid #444;
            border-radius:4px;
            background:#222;
            color:white;
            height:16px;
        }

        QProgressBar::chunk{
            background:#00cc66;
        }
        """)

        self.pulse = InfoRow("Market Pulse")
        self.risk = InfoRow("Risk")
        self.entry = InfoRow("Entry")
        self.stop = InfoRow("Stop Loss")
        self.target = InfoRow("Take Profit")
        self.leverage = InfoRow("Leverage")

        reason_title = QLabel("Reasons")
        reason_title.setStyleSheet("""
        color:#888;
        font-size:11px;
        """)

        self.reasons = QLabel("--")
        self.reasons.setWordWrap(True)
        self.reasons.setStyleSheet("""
        color:white;
        font-size:12px;
        """)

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

        signal = decision.recommendation.upper()

        if signal == "LONG":
            color = "#00ff88"

        elif signal == "SHORT":
            color = "#ff4444"

        else:
            color = "#ffaa00"
        self.signal.setValue(signal)
        self.signal.value.setStyleSheet(f"""
        color:{color};
        font-size:18px;
        font-weight:bold;
        """)

        confidence = int(decision.confidence)
        print("GUI RECEIVED CONFIDENCE:", decision.confidence)
        self.confidence.setValue(f"{confidence}%")
        self.confidence_bar.setValue(confidence)

        self.pulse.setValue(
            decision.market_pulse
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