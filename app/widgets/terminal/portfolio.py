"""
Professional Portfolio Widget
"""

from PySide6.QtCore import Qt
from ui import theme as ui_theme
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QVBoxLayout,
    QGridLayout,
    QFrame,
)
from app.widgets.terminal.funding_goal import FundingGoalWidget


class Portfolio(QFrame):

    def __init__(self, title, size=16):

        super().__init__()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)

        self.title = QLabel(title)
        self.title.setStyleSheet(
            "color:%s;font-size:11px;"
            % ui_theme.theme().color("text_dim")
        )

        self.value = QLabel("--")
        self.value.setAlignment(Qt.AlignCenter)

        self.value.setStyleSheet(
            "color:%s;font-size:%dpx;font-weight:bold;"
            "font-family:%s;"
            % (
                ui_theme.theme().color("text"),
                size,
                ui_theme.NUMERIC_FONT_FAMILY,
            )
        )

        layout.addWidget(self.title)
        layout.addWidget(self.value)

        self.setStyleSheet(
            """
        QFrame{
            background:%s;
            border:1px solid %s;
            border-radius:6px;
        }
        """
            % (
                ui_theme.theme().color("panel"),
                ui_theme.theme().color("border"),
            )
        )

    def set_value(self, value):

        self.value.setText(str(value))


class PortfolioWidget(QWidget):

    def __init__(self):

        super().__init__()

        root = QVBoxLayout(self)

        title = QLabel("PORTFOLIO")

        title.setAlignment(Qt.AlignCenter)

        title.setStyleSheet(
            "color:%s;font-size:15px;font-weight:bold;"
            % ui_theme.theme().color("text")
        )

        root.addWidget(title)
        self.funding_goal = FundingGoalWidget()
        root.addWidget(self.funding_goal)

        # Hero row: the three numbers the operator actually watches.
        # Enlarged (40px) so balance and live PnL read at a glance.
        hero = QGridLayout()
        hero.setSpacing(6)

        self.balance = Portfolio("Wallet Balance", size=40)
        self.unrealized = Portfolio("Unrealized PnL", size=40)
        self.realized = Portfolio("Realized PnL", size=40)

        hero.addWidget(self.balance, 0, 0)
        hero.addWidget(self.unrealized, 0, 1)
        hero.addWidget(self.realized, 0, 2)

        root.addLayout(hero)

        grid = QGridLayout()

        self.equity = Portfolio("Net Equity")
        self.margin = Portfolio("Available Margin")
        self.win_rate = Portfolio("Paper Win Rate")
        self.trades = Portfolio("Closed Trades")

        grid.addWidget(self.equity, 0, 0)
        grid.addWidget(self.margin, 0, 1)
        grid.addWidget(self.win_rate, 1, 0)
        grid.addWidget(self.trades, 1, 1)

        root.addLayout(grid)

        root.addStretch()

    def update_portfolio(self, state, funding_goal=None):

        self.balance.set_value(
            f"${state.balance:,.2f}"
        )

        self.equity.set_value(
            f"${state.equity:,.2f}"
        )

        self.margin.set_value(
            f"${state.margin:,.2f}"
        )

        self.realized.set_value(
            f"${state.realized_pnl:,.2f}"
        )

        self.unrealized.set_value(
            f"${state.unrealized_pnl:,.2f}"
        )
        self.win_rate.set_value(f"{state.win_rate:.1f}%")
        self.trades.set_value(str(state.trades))
        self.funding_goal.update_goal(funding_goal)