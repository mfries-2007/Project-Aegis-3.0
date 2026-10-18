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

        def fmt(value, digits=2):
            if value is None:
                return "--"

            try:
                return f"{value:.{digits}f}"
            except Exception:
                return str(value)

        self.values["RSI"].setText(
            fmt(indicators.get("rsi14"))
        )

        self.values["EMA20"].setText(
            fmt(indicators.get("ema20"))
        )

        self.values["EMA50"].setText(
            fmt(indicators.get("ema50"))
        )

        # Your engine currently calculates SMA20
        self.values["SMA200"].setText(
            fmt(indicators.get("sma20"))
        )

        self.values["ATR"].setText(
            fmt(indicators.get("atr14"))
        )

        self.values["ADX"].setText(
            fmt(indicators.get("adx14"))
        )

        self.values["VWAP"].setText(
            fmt(indicators.get("vwap"))
        )

        self.values["Momentum"].setText(
            fmt(indicators.get("momentum"))
        )

        macd = indicators.get("macd")

        if macd:
            self.values["MACD"].setText(
                fmt(macd.get("histogram"), 4)
            )
        else:
            self.values["MACD"].setText("--")

        boll = indicators.get("bollinger")

        if boll:
            upper = fmt(boll.get("upper"))
            lower = fmt(boll.get("lower"))

            self.values["Bollinger"].setText(
                f"{upper}/{lower}"
            )
        else:
            self.values["Bollinger"].setText("--")
