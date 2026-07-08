"""
Indicator Panel
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QGridLayout,
    QVBoxLayout,
)


class IndicatorPanel(QWidget):

    def __init__(self):

        super().__init__()

        root = QVBoxLayout(self)

        title = QLabel("INDICATORS")

        title.setAlignment(Qt.AlignCenter)

        title.setStyleSheet("""
        font-size:14px;
        font-weight:bold;
        """)

        root.addWidget(title)

        grid = QGridLayout()

        root.addLayout(grid)

        self.values = {}

        indicators = [

            "RSI",

            "EMA20",

            "EMA50",

            "SMA200",

            "ATR",

            "ADX",

            "MACD",

            "VWAP",

            "Momentum",

            "Bollinger",

        ]

        for i, name in enumerate(indicators):

            label = QLabel(name)

            value = QLabel("--")

            value.setAlignment(Qt.AlignRight)

            grid.addWidget(label, i, 0)

            grid.addWidget(value, i, 1)

            self.values[name] = value

        root.addStretch()

    def update_data(self, indicators):

        self.values["RSI"].setText(
            f"{indicators['rsi14']:.2f}"
        )

        self.values["EMA20"].setText(
            f"{indicators['ema20']:.2f}"
        )

        self.values["EMA50"].setText(
            f"{indicators['ema50']:.2f}"
        )

        self.values["SMA200"].setText(
            f"{indicators['sma200']:.2f}"
        )

        self.values["ATR"].setText(
            f"{indicators['atr14']:.2f}"
        )

        self.values["ADX"].setText(
            f"{indicators['adx14']:.2f}"
        )

        self.values["VWAP"].setText(
            f"{indicators['vwap']:.2f}"
        )

        self.values["Momentum"].setText(
            f"{indicators['momentum']:.2f}"
        )

        self.values["MACD"].setText(
            f"{indicators['macd']['histogram']:.4f}"
        )

        upper = indicators["bollinger"]["upper"]

        lower = indicators["bollinger"]["lower"]

        self.values["Bollinger"].setText(
            f"{upper:.1f}/{lower:.1f}"
        )