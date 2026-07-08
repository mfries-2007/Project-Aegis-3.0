from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout

import pyqtgraph as pg

from app.services.chart_service import ChartService


class ChartWidget(QWidget):

    def __init__(self):

        super().__init__()

        self.service = ChartService()

        layout = QVBoxLayout(self)

        self.plot = pg.PlotWidget()

        self.plot.showGrid(x=True, y=True)

        self.curve = self.plot.plot()

        layout.addWidget(self.plot)

        self.timer = QTimer(self)

        self.timer.timeout.connect(self.refresh)

        self.timer.start(1000)

        self.refresh()

    def refresh(self):

        try:

            candles = self.service.candles()

            if not candles:
                return

            closes = []

            for candle in candles:
                closes.append(candle["close"])

            self.curve.setData(closes)

        except Exception as e:

            print(e)

    def closeEvent(self, event):

        self.timer.stop()

        super().closeEvent(event)