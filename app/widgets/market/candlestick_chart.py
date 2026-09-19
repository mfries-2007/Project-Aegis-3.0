"""
AEGIS Professional Candlestick Chart
"""

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout

import pyqtgraph as pg

from app.widgets.market.candlestick_item import CandlestickItem
from app.services.market_service import MarketService


class CandlestickChart(QWidget):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.setContentsMargins(0, 0, 0, 0)

        self.plot = pg.PlotWidget()

        from ui import theme as ui_theme
        self.plot.setBackground(ui_theme.theme().color("panel"))

        self.plot.showGrid(x=True, y=True, alpha=0.25)

        self.plot.setMenuEnabled(False)

        self.plot.setMouseEnabled(x=True, y=True)

        self.plot.hideButtons()

        layout.addWidget(self.plot)

        self.market = MarketService()

        self.candles = CandlestickItem()

        self.plot.addItem(self.candles)


    def update_chart(
        self,
        candles,
    ):
        if not candles : return

        try:
            chart = []
            for i, candle in enumerate(candles):
                chart.append(
                    (
                        i,
                        float(candle["open"]),
                        float(candle["high"]),
                        float(candle["low"]),
                        float(candle["close"]),
                    )
                )
            self.candles.setData(chart)
            self.plot.enableAutoRange()
        except Exception as e:
            print("Chart:", e)
   