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

from app.widgets.terminal.ai_metrics import AIMetrics
from app.widgets.terminal.probability_panel import ProbabilityPanel
from app.widgets.terminal.position_intelligence import PositionIntelligence
from app.widgets.terminal.trade_explanation import TradeExplanation
from app.widgets.terminal.risk_gauge import RiskGauge

from app.widgets.terminal.trade_quality_panel import TradeQualityPanel
from app.widgets.terminal.market_bias_panel import MarketBiasPanel
from app.widgets.terminal.market_state_panel import MarketStatePanel
from app.widgets.terminal.action_panel import ActionPanel
from app.widgets.terminal.entry_quality_panel import EntryQualityPanel
from app.widgets.terminal.exit_signal_panel import ExitSignalPanel

from app.widgets.terminal.signal_history_panel import SignalHistoryPanel
from app.widgets.terminal.analytics_panel import AnalyticsPanel


class ModuleManager:

    def __init__(self):

        self.toolbar = TerminalToolbar()

        self.chart = CandlestickChart()
        self.orderbook = OrderBookWidget()

        self.ai_pulse = AIPulse()
        self.ai_decision = AIPanel()

        self.portfolio = PortfolioWidget()
        self.positions = PositionsPanel()

        self.indicators = IndicatorPanel()

        self.ai_metrics = AIMetrics()
        self.probability = ProbabilityPanel()
        self.position_intelligence = PositionIntelligence()
        self.trade_explanation = TradeExplanation()
        self.risk = RiskGauge()

        self.trade_quality = TradeQualityPanel()
        self.market_bias = MarketBiasPanel()
        self.market_state = MarketStatePanel()
        self.action = ActionPanel()
        self.entry_quality = EntryQualityPanel()
        self.exit_signal = ExitSignalPanel()

        self.signal_history = SignalHistoryPanel()

        self.analytics = AnalyticsPanel()