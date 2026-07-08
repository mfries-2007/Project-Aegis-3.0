"""
AEGIS Layout Manager

Responsible only for arranging modules.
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

        self.root.setSpacing(8)

    def build(self, modules):

        # ==========================
        # TOP TOOLBAR
        # ==========================

        self.root.addWidget(
            modules.toolbar
        )

        # ==========================
        # MAIN AREA
        # ==========================

        main = QHBoxLayout()

        self.root.addLayout(main)

        # --------------------------------
        # LEFT COLUMN
        # --------------------------------

        left = QVBoxLayout()

        left.addWidget(
            modules.ai,
            4,
        )

        left.addWidget(
            modules.portfolio,
            4,
        )

        left.addStretch(2)

        # --------------------------------
        # CENTER COLUMN
        # --------------------------------

        center = QVBoxLayout()

        center.addWidget(
            modules.chart,
            6,
        )

        bottom = QHBoxLayout()

        bottom.addWidget(
            modules.positions,
            6,
        )

        bottom.addWidget(
            modules.ai_decision,
            4,
        )

        center.addLayout(
            bottom,
            4,
        )

        # --------------------------------
        # RIGHT COLUMN
        # --------------------------------

        right = QVBoxLayout()

        right.addWidget(
            modules.orderbook,
            75,
        )

        right.addWidget(
            modules.indicators,
            25,
        )

        # --------------------------------

        main.addLayout(
            left,
            1,
        )

        main.addLayout(
            center,
            4,
        )

        main.addLayout(
            right,
            1,
        )