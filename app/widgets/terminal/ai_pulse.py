"""
AEGIS AI Pulse
"""

from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QVBoxLayout,
    QGridLayout,
)

from PySide6.QtCore import Qt


class AIPulse(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("AI PULSE")
        title.setAlignment(Qt.AlignCenter)

        layout.addWidget(title)

        grid = QGridLayout()

        self.market_bias = QLabel("--")
        self.strength = QLabel("--")
        self.trend = QLabel("--")
        self.momentum = QLabel("--")
        self.volatility = QLabel("--")
        self.funding = QLabel("--")
        self.market_mood = QLabel("--")
        self.summary = QLabel("--")

        rows = [

            ("Market Bias", self.market_bias),

            ("Strength", self.strength),

            ("Trend", self.trend),

            ("Momentum", self.momentum),

            ("Volatility", self.volatility),

            ("Funding", self.funding),

            ("Market Mood", self.market_mood),

            ("Summary", self.summary),

        ]

        for row, (name, value) in enumerate(rows):

            grid.addWidget(QLabel(name), row, 0)

            grid.addWidget(value, row, 1)

        layout.addLayout(grid)

    def update_pulse(self, market):

        rec = market.recommendation

        if rec in {"BUY", "STRONG BUY"}:
            bias = "Bullish"
        elif rec in {"SELL", "STRONG SELL"}:
            bias = "Bearish"
        else:
            bias = "Neutral"
        self.market_bias.setText(bias)

        self.strength.setText(f"{market.confidence}%")

        self.trend.setText(rec)

        self.momentum.setText(
            "--" if market.momentum is None else f"{market.momentum:.2f}"
        )

        self.volatility.setText(
            "--" if market.atr is None else f"{market.atr:.2f}"
        )

        self.funding.setText("--")

        self.market_mood.setText(bias)

        self.summary.setText(f"{rec} ({market.confidence}%)")
