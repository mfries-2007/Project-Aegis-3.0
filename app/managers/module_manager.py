"""
AEGIS Module Manager

Creates every UI module exactly once.

Simplified 2026-09-23 per operator request: the terminal keeps only
decision-relevant panels — portfolio (balance + live PnL), the
trade-taking section with its reasons, open positions, the phase
analytics tracker, and the strategy efficiency table. The chart and
orderbook live on the Market page; the raw indicator/probability/bias
panels were analysis intermediates the decision engine already
consumes, so the operator no longer duplicates that reading.
"""

from app.widgets.terminal.toolbar import TerminalToolbar
from app.widgets.terminal.ai_panel import AIPanel
from app.widgets.terminal.portfolio import PortfolioWidget
from app.widgets.terminal.positions_panel import PositionsPanel
from app.widgets.terminal.closed_trades_panel import ClosedTradesPanel
from app.widgets.terminal.action_panel import ActionPanel
from app.widgets.terminal.trade_explanation import TradeExplanation
from app.widgets.terminal.strategy_efficiency import StrategyEfficiencyPanel
from app.widgets.terminal.maker_panel import MakerTrialPanel
from app.widgets.terminal.funnel_panel import FunnelPanel
from app.widgets.terminal.latency_panel import LatencyPanel
from app.widgets.terminal.uptime_panel import UptimePanel
from app.widgets.terminal.accrual_panel import AccrualPanel
from app.widgets.terminal.analytics_panel import AnalyticsPanel


class ModuleManager:

    def __init__(self):

        self.toolbar = TerminalToolbar()

        self.ai_decision = AIPanel()

        self.portfolio = PortfolioWidget()
        self.positions = PositionsPanel()

        self.closed_trades = ClosedTradesPanel()

        self.action = ActionPanel()
        self.trade_explanation = TradeExplanation()

        self.strategy_efficiency = StrategyEfficiencyPanel()

        self.maker_trial = MakerTrialPanel()

        self.funnel = FunnelPanel()

        self.latency = LatencyPanel()

        self.uptime = UptimePanel()

        self.accrual = AccrualPanel()

        self.analytics = AnalyticsPanel()
