from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QWidget, QVBoxLayout


import pyqtgraph as pg

from app.services.chart_service import ChartService


# Redraw cadence. Was 1000 ms, and the operator reported the app as
# "refreshing every second and not working properly" - that timer was
# the visible symptom. Every tick reloaded the candle series AND forced
# a full pyqtgraph redraw even when the last close was identical, so a
# 1 Hz flicker ran on top of the terminal's 3 s refresh.
#
# Candles on this system are 1-minute bars (see scalping config), so a
# 1 Hz redraw could not show a new candle anyway - it could only show
# the same one again. 5 s matches the watchlist and stays well inside
# one candle's lifetime.
CHART_REFRESH_MS = 5000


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

        self.timer.start(CHART_REFRESH_MS)

        # Only redraw while actually on screen. A QTimer keeps firing
        # for a widget on a hidden page, so leaving the Market page open
        # in the background still paid the fetch + redraw cost.
        self._last_closes = None

        self.refresh()

    def showEvent(self, event):
        super().showEvent(event)
        if not self.timer.isActive():
            self.timer.start(CHART_REFRESH_MS)
        self.refresh()

    def hideEvent(self, event):
        self.timer.stop()
        super().hideEvent(event)

    def refresh(self):

        try:

            candles = self.service.candles()

            if not candles:
                return

            closes = [candle["close"] for candle in candles]

            # Unchanged series -> unchanged pixels. setData() forces a
            # full pyqtgraph re-render, so skipping it is what stops the
            # flicker when the market has not moved.
            if closes == self._last_closes:
                return
            self._last_closes = closes

            self.curve.setData(closes)

        except Exception as e:

            print(e)

    def closeEvent(self, event):

        self.timer.stop()

        super().closeEvent(event)
