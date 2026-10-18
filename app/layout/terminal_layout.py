"""
AEGIS Layout Manager

Simplified 2026-09-23 per operator request — two columns:

LEFT  : portfolio (enlarged balance + live PnL), strategy
        efficiency table, maker trial, decision funnel, order
        latency, uptime, accrual, phase analytics tracker, and
        open positions.
RIGHT : the trade-taking section (AI decision + action panel) with
        the decision reasons beneath it, and recently-closed
        trades.
"""

from PySide6.QtWidgets import (
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
)


class TerminalLayout(QWidget):

    def __init__(self):

        super().__init__()

        self.root = QVBoxLayout(self)

        self.root.setContentsMargins(
            8,
            8,
            8,
            8,
        )

        self.root.setSpacing(6)

    def build(self, m):

        self.root.addWidget(
            m.toolbar
        )

        body = QHBoxLayout()
        body.setSpacing(6)

        self.root.addLayout(body)

        # ==========================
        # LEFT COLUMN — money + tracking
        # ==========================

        left = QVBoxLayout()
        left.setSpacing(6)

        left.addWidget(
            m.portfolio
        )

        left.addWidget(
            m.strategy_efficiency,
            1,
        )

        left.addWidget(
            m.maker_trial,
        )

        # Live "why is the scanner flat" readout. Sits next to the maker
        # trial because both answer the same operator question — is the
        # system trading, and if not, what stopped it.
        left.addWidget(
            m.funnel,
        )

        # Order-latency status light: with the funnel above it, the
        # operator can see both halves of "why is this not trading" -
        # whether the signal survived, and whether the order arrived
        # while the signal was still fresh.
        left.addWidget(
            m.latency,
        )

        left.addWidget(
            m.uptime,
        )

        left.addWidget(
            m.accrual,
        )

        left.addWidget(
            m.analytics,
            1,
        )

        # OPEN POSITIONS moved here (2026-10-02): the operator asked
        # for the positions table to sit on the left under the other
        # tracking panels. The slot it vacated in the right column now
        # carries recently-closed trades, so open and closed sit
        # together on one side instead of being split across the
        # screen.
        left.addWidget(
            m.positions,
            1,
        )

        # ==========================
        # RIGHT COLUMN — trading + positions
        # ==========================

        right = QVBoxLayout()
        right.setSpacing(6)

        right.addWidget(
            m.ai_decision
        )

        right.addWidget(
            m.action
        )

        right.addWidget(
            m.trade_explanation,
            1,
        )

        right.addWidget(
            m.closed_trades,
            1,
        )

        body.addLayout(
            left,
            1,
        )

        body.addLayout(
            right,
            1,
        )
