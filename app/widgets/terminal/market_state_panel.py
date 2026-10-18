from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout
from PySide6.QtCore import Qt


class MarketStatePanel(QFrame):

    def __init__(self):

        super().__init__()

        self.setFrameShape(QFrame.StyledPanel)

        layout = QVBoxLayout(self)

        title = QLabel("MARKET STATE")
        title.setAlignment(Qt.AlignCenter)

        self.state = QLabel("--")
        self.state.setAlignment(Qt.AlignCenter)

        layout.addWidget(title)
        layout.addWidget(self.state)

    def update_panel(self, ai):

        self.state.setText(
            ai.market_state
        )
