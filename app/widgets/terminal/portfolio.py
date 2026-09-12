"""
Professional Portfolio Widget
"""

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget,
    QLabel,
    QVBoxLayout,
    QGridLayout,
    QFrame,
)
from app.widgets.terminal.funding_goal import FundingGoalWidget


class Portfolio(QFrame):

    def __init__(self, title):

        super().__init__()

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)

        self.title = QLabel(title)
        self.title.setStyleSheet("""
        color:#888;
        font-size:11px;
        """)

        self.value = QLabel("--")
        self.value.setAlignment(Qt.AlignCenter)

        self.value.setStyleSheet("""
        color:white;
        font-size:16px;
        font-weight:bold;
        """)

        layout.addWidget(self.title)
        layout.addWidget(self.value)

        self.setStyleSheet("""
        QFrame{
            background:#1d1d1d;
            border:1px solid #333;
            border-radius:6px;
        }
        """)

    def set_value(self, value):

        self.value.setText(str(value))


class PortfolioWidget(QWidget):

    def __init__(self):

        super().__init__()

        root = QVBoxLayout(self)

        title = QLabel("PORTFOLIO")

        title.setAlignment(Qt.AlignCenter)

        title.setStyleSheet("""
        color:white;
        font-size:15px;
        font-weight:bold;
        """)

        root.addWidget(title)
        self.funding_goal = FundingGoalWidget()
        root.addWidget(self.funding_goal)

        grid = QGridLayout()

        self.balance = Portfolio("Wallet Balance")
        self.equity = Portfolio("Net Equity")
        self.margin = Portfolio("Available Margin")
        self.realized = Portfolio("Realized PnL")
        self.unrealized = Portfolio("Unrealized PnL")
        self.win_rate = Portfolio("Paper Win Rate")
        self.trades = Portfolio("Closed Trades")

        grid.addWidget(self.balance,0,0)
        grid.addWidget(self.equity,0,1)
        grid.addWidget(self.margin,1,0)
        grid.addWidget(self.realized,1,1)
        grid.addWidget(self.unrealized,2,0,1,2)
        grid.addWidget(self.win_rate,3,0)
        grid.addWidget(self.trades,3,1)

        root.addLayout(grid)

        root.addStretch()

    def set_paper_mode(self, enabled):
        self.win_rate.setVisible(enabled)
        self.trades.setVisible(enabled)
        self.funding_goal.setVisible(enabled and self.funding_goal.isVisible())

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