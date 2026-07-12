"""
AEGIS Professional Trading Terminal
"""

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
)
from PySide6.QtCore import (
    QThread,
    QTimer,
    Qt,
    QMetaObject,
)

from app.layout.terminal_layout import TerminalLayout
from app.managers.module_manager import ModuleManager

from app.widgets.market.candlestick_chart import CandlestickChart
from app.widgets.market.orderbook_widget import OrderBookWidget
from app.widgets.terminal.toolbar import TerminalToolbar
from app.widgets.terminal.watchlist import LeftSidebar
from app.widgets.terminal.ai_panel import AIPanel

from app.widgets.terminal.positions_panel import PositionsPanel
from app.widgets.terminal.indicator_panel import IndicatorPanel

from app.workers.terminal_worker import TerminalWorker

class Terminal(QWidget):

    def __init__(self):

        super().__init__()

        self.module = ModuleManager()
        
        self.layout_manager = TerminalLayout()
        self.layout_manager.build(self.module)
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0,0,0,0)
        layout.addWidget(self.layout_manager)

        self.module.toolbar

        self.layout_manager.root.addWidget(self.module.toolbar)

        
        # =====================================
        # TERMINAL WORKER
        # =====================================

        self.thread = QThread()
        self.worker = TerminalWorker()
        self.worker.moveToThread(self.thread)
        self.worker.updated.connect(self.update_terminal)
        self.worker.failed.connect(print)
       
        self.thread.start()
        
        self.timer = QTimer(self)

        self.timer.timeout.connect(
         
            lambda: QMetaObject.invokeMethod(
                self.worker,
                "refresh",
                Qt.QueuedConnection,
            )
        )
        self.timer.start(3000)
        QTimer.singleShot(
            0,
            lambda: QMetaObject.invokeMethod(
                self.worker,
                "refresh",
                Qt.QueuedConnection,
            ),
        )


    def update_terminal(self, state):
        print("GUI PRICE:", state.market.price)
        print("GUI RSI:", state.market.rsi)
        # Chart (coming later)
        # self.module.chart.update_chart(state.market.candles)
        print("Orderbook state")
        print(state.orderbook)
        if state.orderbook is not None:
            self.module.orderbook.update_orderbook(
                state.orderbook
            )
        self.module.toolbar.update_toolbar(
            state.market
        )
        self.module.ai_pulse.update_pulse(
            state.market
        )
        
        self.module.portfolio.update_portfolio(
            state.portfolio
        )

        self.module.positions.update_positions(
            state.positions
        )
        self.module.ai_decision.update_panel(
            state.ai
        )
        self.module.ai_pulse.update_pulse(
            state.market
        )
        
        self.module.indicators.update_data(
    {
        "rsi14": state.market.rsi,
        "ema20": state.market.ema20,
        "ema50": state.market.ema50,
        "sma20": None,          # we'll improve this shortly
        "atr14": state.market.atr,
        "adx14": state.market.adx,
        "vwap": None,
        "momentum": None,
        "macd": state.market.macd,
        "bollinger": None,
    }
)

    def closeEvent(self, event):
        self.timer.stop()

        QMetaObject.invokeMethod(

            self.worker,

            "stop",

            Qt.QueuedConnection,

        )
        self.worker.stop()

        self.thread.quit()

        if not self.thread.wait(5000):

            self.thread.terminate()

            self.thread.wait()

        self.worker.deleteLater()

        self.thread.deleteLater()

        super().closeEvent(event)