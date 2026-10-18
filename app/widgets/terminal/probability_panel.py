from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class ProbabilityPanel(QFrame):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Market Probability"))

        self.bull = QLabel("--")
        self.bear = QLabel("--")

        layout.addWidget(self.bull)
        layout.addWidget(self.bear)

    def update_probability(self, ai):

        self.bull.setText(
            f"Bull : {ai.bull_probability:.1f}%"
        )

        self.bear.setText(
            f"Bear : {ai.bear_probability:.1f}%"
        )
