"""
AEGIS Layout Manager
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
        # LEFT COLUMN
        # ==========================

        left = QVBoxLayout()
        left.setSpacing(6)

        left.addWidget(
            m.ai_pulse
        )

        left.addWidget(
            m.portfolio
        )

        left.addWidget(
            m.risk
        )

        left.addWidget(
            m.trade_quality
        )

        # ==========================
        # CENTER COLUMN
        # ==========================

        center = QVBoxLayout()
        center.setSpacing(6)

        center.addWidget(
            m.ai_metrics
        )

        center.addWidget(
            m.positions
        )

        center.addWidget(
            m.ai_decision
        )

        center.addWidget(
            m.trade_explanation
        )

        center.addWidget(
            m.signal_history
        )

        # ==========================
        # RIGHT COLUMN
        # ==========================

        right = QVBoxLayout()
        right.setSpacing(6)

        right.addWidget(
            m.probability
        )

        right.addWidget(
            m.market_bias
        )

        right.addWidget(
            m.market_state
        )

        right.addWidget(
            m.position_intelligence
        )

        right.addWidget(
            m.entry_quality
        )

        right.addWidget(
            m.exit_signal
        )

        right.addWidget(
            m.action
        )

        right.addWidget(
            m.indicators
        )

        right.addWidget(
            m.analytics,
            2,
        )

        body.addLayout(
            left,
            2,
        )

        body.addLayout(
            center,
            4,
        )

        body.addLayout(
            right,
            3,
        )