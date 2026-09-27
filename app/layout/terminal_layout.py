"""
AEGIS Layout Manager

Simplified 2026-09-23 per operator request — two columns:

LEFT  : portfolio (enlarged balance + live PnL), strategy efficiency
        table, phase analytics tracker.
RIGHT : the trade-taking section (AI decision + action panel) with the
        decision reasons beneath it, and open positions.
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
            m.positions,
            1,
        )

        body.addLayout(
            left,
            2,
        )

        body.addLayout(
            right,
            3,
        )