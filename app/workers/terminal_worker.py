"""
Unified Terminal Worker
"""

import logging

from PySide6.QtCore import QObject, Signal, Slot

from app.services.market_service import MarketService
from app.services.analysis_service import AnalysisService
from app.services.orderbook_service import OrderBookService
from app.services.terminal_state_service import TerminalStateService

logger = logging.getLogger("aegis.terminal_worker")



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

        # Overlap guard (2026-10-02). build() blocks on exchange round
        # trips; measured 2.87 s against a 3 s timer, so the queue could
        # never drain and any extra latency compounded without bound -
        # the UI kept rendering newer states off the back of a backlog,
        # which reads as "lagging" and "refreshing constantly". A tick
        # that arrives while the previous refresh is still running is
        # dropped: the one in flight will publish fresher data than the
        # tick we are skipping.
        self._refreshing = False
        self.skipped_ticks = 0

        # Last state that BUILT successfully. When a refresh raises we
        # re-emit this instead of staying silent: a silent failure left
        # every panel frozen on stale numbers with no indication that
        # anything had gone wrong (2026-10-02 - the operator saw the
        # terminal "glitch" as panels that stopped or flickered).
        self._last_good = None

    @Slot()
    def refresh(self):

        if not self.running:
            return

        if self._refreshing:
            self.skipped_ticks += 1
            return
        self._refreshing = True
        try:
            state = self.state.build()
            self._last_good = state
            self.updated.emit(state)
        except Exception as e:
            import traceback
            detail = traceback.format_exc()
            # Record it where it can actually be read: data/logs/, not
            # a console nobody has open (the aegis.log previously held
            # startup lines only, so refresh faults were invisible).
            logger.error("terminal refresh failed: %s", detail)
            if self._last_good is not None:
                # Keep the UI live on the last good reading rather than
                # freezing it; the failed signal marks it as stale.
                self.updated.emit(self._last_good)
            self.failed.emit(str(e))
        finally:
            self._refreshing = False

    @Slot()
    def stop(self):

        self.running = False
