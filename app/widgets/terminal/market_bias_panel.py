from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout
from PySide6.QtCore import Qt


class MarketBiasPanel(QFrame):

    def __init__(self):

        super().__init__()

        self.setFrameShape(QFrame.StyledPanel)

        layout = QVBoxLayout(self)

        title = QLabel("MARKET BIAS")
        title.setAlignment(Qt.AlignCenter)

        self.bias = QLabel("--")
        self.bias.setAlignment(Qt.AlignCenter)

        self.bull = QLabel("--")
        self.bear = QLabel("--")

        layout.addWidget(title)
        layout.addWidget(self.bias)
        layout.addWidget(self.bull)
        layout.addWidget(self.bear)

    def update_panel(self, ai):

        bias = ai.market_bias

        self.bias.setText(
            bias.get("bias", "--")
        )

        self.bull.setText(
            f"Bullish : {bias.get('bullish',0)}%"
        )

        self.bear.setText(
            f"Bearish : {bias.get('bearish',0)}%"
        )
