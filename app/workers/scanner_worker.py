"""Always-on scanner worker.

The scanner tick performs blocking network I/O (AnalysisService fetches
candles and price; exchange/client.py uses timeout=10). It used to be
driven by a QTimer on the main thread, which meant Qt could not paint,
process input, or resize for the duration of every tick — the window
showed as "Not Responding" whenever a scan ran slow.

It also caused a second, worse failure. data/execution/app_heartbeat.json
is written by autostart_service.write_heartbeat on the SAME main-thread
timer, and backtest_output/watchdog.ps1 treats that file older than 10
minutes as a dead app and relaunches. A blocked GUI thread therefore
stops the heartbeat, and the watchdog kills an app that was merely busy.
That is the 2026-10-03 pattern of five relaunches in one day.

Moving the tick onto a worker thread fixes both: the main thread stays
free, so the heartbeat keeps being written on schedule.

scan_once() mutates module-level state guarded by its own `_busy` flag,
and touches the paper_trading_service singleton. That singleton is
already reached concurrently from TerminalWorker's thread today, so this
relocates an existing race rather than creating a new class of one. The
`_scanning` guard below mirrors the existing `_busy` guard for safety if
the tick is ever invoked from two places.
"""

import logging

from PySide6.QtCore import QObject, Signal, Slot

logger = logging.getLogger("aegis.scanner_worker")


class ScannerWorker(QObject):
    """Runs one scanner tick per invocation, off the GUI thread."""

    scanned = Signal(object)
    failed = Signal(str)

    def __init__(self):
        super().__init__()
        self.running = True
        self._scanning = False

    @Slot()
    def scan(self):
        if not self.running:
            return

        if self._scanning:
            # A tick is still in flight. It will rotate the same pairs and
            # write a fresher heartbeat than a tick we skip now would.
            return

        self._scanning = True
        try:
            from app.services.always_on_scanner import scan_once

            self.scanned.emit(scan_once())
        except Exception as error:  # noqa: BLE001 - never kill the worker
            logger.error("scanner tick failed: %s", error, exc_info=True)
            self.failed.emit(str(error))
        finally:
            self._scanning = False

    @Slot()
    def stop(self):
        self.running = False
