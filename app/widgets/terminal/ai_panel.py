"""
AEGIS AI Decision Panel
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QFrame,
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

        layout.setSpacing(6)

        title = QLabel("AI DECISION")

        title.setAlignment(Qt.AlignCenter)

        title.setStyleSheet("""
        font-size:14px;
        font-weight:bold;
        color:white;
        """)

        layout.addWidget(title)

        self.signal = InfoRow("Signal")
        self.confidence = InfoRow("Confidence")
        self.pulse = InfoRow("Market Pulse")
        self.risk = InfoRow("Risk")
        self.entry = InfoRow("Entry")
        self.stop = InfoRow("Stop Loss")
        self.target = InfoRow("Take Profit")

        layout.addWidget(self.signal)
        layout.addWidget(self.confidence)
        layout.addWidget(self.pulse)
        layout.addWidget(self.risk)
        layout.addWidget(self.entry)
        layout.addWidget(self.stop)
        layout.addWidget(self.target)

        layout.addStretch()

    def update_panel(self, decision):

        self.signal.setValue(
            decision.get(
                "side",
                "WAIT",
            )
        )

        self.confidence.setValue(
            decision.get(
                "confidence",
                "--",
            )
        )

        self.pulse.setValue(
            "Bullish"
            if decision.get("trade")
            else "Neutral"
        )

        self.risk.setValue("Low")

        self.entry.setValue(
            decision.get(
                "entry",
                "--",
            )
        )

        self.stop.setValue(
            decision.get(
                "stop_loss",
                "--",
            )
        )

        self.target.setValue(
            decision.get(
                "take_profit",
                "--",
            )
        )