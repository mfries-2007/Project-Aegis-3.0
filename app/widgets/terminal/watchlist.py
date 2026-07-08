"""
AEGIS Left Sidebar
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QFrame,
)
from PySide6.QtCore import QTimer
from app.services.market_pulse_service import MarketPulseService


class LeftSidebar(QWidget):

    def __init__(self):

        super().__init__()

        root = QVBoxLayout(self)

        root.setContentsMargins(6, 6, 6, 6)

        root.setSpacing(10)

        # =====================================
        # AI MARKET PULSE
        # =====================================

        pulse = QFrame()

        pulse_layout = QVBoxLayout(pulse)

        title = QLabel("AI MARKET PULSE")

        title.setAlignment(Qt.AlignCenter)

        title.setStyleSheet(
            "font-size:13px;font-weight:bold;"
        )

        pulse_layout.addWidget(title)

        self.trend = QLabel("Trend : --")
        self.momentum = QLabel("Momentum : --")
        self.volatility = QLabel("Volatility : --")
        self.volume = QLabel("Volume : --")
        self.sentiment = QLabel("Sentiment : --")

        pulse_layout.addWidget(self.trend)
        pulse_layout.addWidget(self.momentum)
        pulse_layout.addWidget(self.volatility)
        pulse_layout.addWidget(self.volume)
        pulse_layout.addWidget(self.sentiment)

        root.addWidget(pulse)

        # =====================================
        # WATCHLIST
        # =====================================

        watch_title = QLabel("WATCHLIST")

        watch_title.setAlignment(Qt.AlignCenter)

        watch_title.setStyleSheet(
            "font-size:13px;font-weight:bold;"
        )

        root.addWidget(watch_title)

        self.list = QListWidget()

        root.addWidget(self.list)

        for symbol in [

            "BTCUSDT",

            "ETHUSDT",

            "SOLUSDT",

            "XRPUSDT",

            "BNBUSDT",

            "DOGEUSDT",

        ]:

            self.list.addItem(
                QListWidgetItem(symbol)
            )

        self.list.setCurrentRow(0)
        
        self.service = MarketPulseService()

        self.timer = QTimer(self)

        self.timer.timeout.connect(self.refresh)

        self.timer.start(5000)

        self.refresh()

    def update_pulse(
        self,
        trend,
        momentum,
        volatility,
        volume,
        sentiment,
    ):

        self.trend.setText(
            f"Trend : {trend}"
        )

        self.momentum.setText(
            f"Momentum : {momentum}"
        )

        self.volatility.setText(
            f"Volatility : {volatility}"
        )

        self.volume.setText(
            f"Volume : {volume}"
        )

        self.sentiment.setText(
            f"Sentiment : {sentiment}"
        )
    def refresh(self):
        try:
            pulse = self.service.pulse()

            if pulse is None:
                return

            self.update_pulse(
                pulse["trend"],
                pulse["momentum"],
                pulse["volatility"],
                pulse["volume"],
                pulse["sentiment"],
            )

        except Exception as e:
            print("Market Pulse:", e)