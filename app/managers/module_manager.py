"""
AEGIS Module Manager

Creates every UI module exactly once.
"""

from app.widgets.market.candlestick_chart import CandlestickChart
from app.widgets.market.orderbook_widget import OrderBookWidget
from app.widgets.terminal.toolbar import TerminalToolbar
from app.widgets.terminal.ai_panel import AIPanel
from app.widgets.terminal.ai_panel import AIPanel
from app.widgets.terminal.portfolio import Portfolio
from app.widgets.terminal.positions_panel import PositionsPanel
from app.widgets.terminal.indicator_panel import IndicatorPanel


class ModuleManager:

    def __init__(self): 
        self.ai_panel = AIPanel()
        
        self.toolbar = TerminalToolbar

        self.chart = CandlestickChart()

        self.orderbook = OrderBookWidget()

        self.ai = AIPanel()

        self.portfolio = Portfolio()

        self.positions = PositionsPanel()

        self.indicators = IndicatorPanel()