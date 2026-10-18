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
from app.widgets.terminal.active_wallet import ActiveWalletWidget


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

    def set_unavailable(self):

        """Show an em dash instead of a number we do not have.

        2026-10-02: a transient exchange auth rejection used to be
        rendered as a real "$0.00". An em dash says "the last read
        failed", which is the truth; a zero says "your account is
        empty", which is a lie that reads like an account wipe.
        """

        self.value.setText("--")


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

        # Active wallet: the operator-approved amount sits with the
        # funding goal: both are operator_policy, not live readings, and
        # both must be visible at a glance rather than buried in the
        # menu that sets them. (2026-10-02: the old gui showed the
        # active wallet as "--" everywhere, so the fix is to show the
        # approved figure immediately beside the funding goal instead of
        # waiting on a separate render pass.)
        #
        # 2026-10-10: this widget was created TWICE here. The first
        # instance was added to the layout but immediately shadowed by
        # the second, so the layout carried an orphan card that
        # update_portfolio() could never reach -- a second permanent
        # "--" on screen. One widget, one layout slot.
        self.active_wallet = ActiveWalletWidget()
        root.addWidget(self.active_wallet)

        # Hero row: the three numbers the operator actually watches.
        # Enlarged (40px) so balance and live PnL read at a glance.
        #
        # (2026-10-10: a "BTC Value" card was added to this row without
        # any code anywhere calling set_value on it, so it rendered a
        # permanent "--". There is no BTC wallet balance to read -- the
        # exchange BTC row is 0 -- and the account is USD-denominated,
        # so the card is removed rather than inventing a number.)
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

    def update_portfolio(self, state, funding_goal=None, active_wallet=None):

        # An unavailable reading keeps the last known good numbers in
        # the state object; we simply refuse to present them as fresh.
        # Showing the stale figure unlabelled is worse than showing
        # nothing, because a number that looks live is acted on.
        live = getattr(state, "available", True)

        if live:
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
        else:
            for card in (
                self.balance,
                self.equity,
                self.margin,
                self.realized,
                self.unrealized,
            ):
                card.set_unavailable()

        self.win_rate.set_value(f"{state.win_rate:.1f}%")
        self.trades.set_value(str(state.trades))
        self.funding_goal.update_goal(funding_goal)
        self.active_wallet.update_wallet(active_wallet)
