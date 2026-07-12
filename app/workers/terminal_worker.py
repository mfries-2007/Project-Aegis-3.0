"""
Unified Terminal Worker
"""

from PySide6.QtCore import QObject, Signal, Slot

from app.services.market_service import MarketService
from app.services.analysis_service import AnalysisService
from app.services.orderbook_service import OrderBookService
from app.services.terminal_state_service import TerminalStateService



class TerminalWorker(QObject):

    updated = Signal(object)
    failed = Signal(str)

    def __init__(self):

        super().__init__()

        self.market = MarketService()
        self.analysis = AnalysisService()
        self.orderbook = OrderBookService()
        self.state = TerminalStateService()

        self.running = True
    @Slot()
    def refresh(self):

        print("REFRESH STARTED")

        if not self.running:
            return

        try:
            state = self.state.build()
            print("STATE BUILT")
            self.updated.emit(state)
            print("STATE EMITTED")
        except Exception as e:
            import traceback
            traceback.print_exc()
            self.failed.emit(str(e))

    @Slot()
    def stop(self):

        self.running = False