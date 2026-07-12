"""
AEGIS Module Manager

Creates every UI module exactly once.
"""

from app.widgets.market.candlestick_chart import CandlestickChart
from app.widgets.market.orderbook_widget import OrderBookWidget

from app.widgets.terminal.toolbar import TerminalToolbar
from app.widgets.terminal.ai_pulse import AIPulse
from app.widgets.terminal.ai_panel import AIPanel
from app.widgets.terminal.portfolio import PortfolioWidget
from app.widgets.terminal.positions_panel import PositionsPanel
from app.widgets.terminal.indicator_panel import IndicatorPanel


class ModuleManager:

    def __init__(self):

        # Top Toolbar
        self.toolbar = TerminalToolbar()

        # Market Widgets
        self.chart = CandlestickChart()
        self.orderbook = OrderBookWidget()

        # AI Widgets
        self.ai_pulse = AIPulse()
        self.ai_decision = AIPanel()

        # Account Widgets
        self.portfolio = PortfolioWidget()
        self.positions = PositionsPanel()

        # Indicators
        self.indicators = IndicatorPanel()