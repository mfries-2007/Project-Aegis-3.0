"""
Background Market Worker
"""

from PySide6.QtCore import QObject
from PySide6.QtCore import Signal
from PySide6.QtCore import Slot

from app.services.market_service import MarketService
from app.services.analysis_service import AnalysisService


class MarketWorker(QObject):

    updated = Signal(dict)
    failed = Signal(str)
    finished = Signal()

    def __init__(self):

        super().__init__()

        self.market = MarketService()
        self.analysis = AnalysisService()

        self._running = True

    @Slot()
    def update(self):

        if not self._running:
            return

        try:

            candles = self.market.latest_candles()

            if not candles:
                return

            result = self.analysis.analyze(candles)

            if self._running:
                self.updated.emit(result)

        except Exception as e:

            if self._running:
                self.failed.emit(str(e))

    @Slot()
    def stop(self):

        self._running = False

        self.finished.emit()
