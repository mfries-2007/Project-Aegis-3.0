"""
Unified Terminal Worker
"""

from PySide6.QtCore import QObject
from PySide6.QtCore import Signal
from PySide6.QtCore import Slot

from app.services.market_service import MarketService
from app.services.analysis_service import AnalysisService
from app.services.orderbook_service import OrderBookService
from app.services.terminal_state_service import TerminalStateService

class TerminalWorker(QObject):

    updated = Signal(dict)

    failed = Signal(str)

    def __init__(self):

        super().__init__()

        self.state = TerminalStateService()

        self.running = True

    @Slot()

    def refresh(self):

        if not self.running:

            return

        try:

            candles = self.market.latest_candles()

            if not candles:

                return

            analysis = self.analysis.analyze(candles)

            book = self.orderbook.get()

            state = self.state.build()

            self.updated.emit(

                state
            )

        except Exception as e:

            self.failed.emit(str(e))

    @Slot()

    def stop(self):

        self.running = False