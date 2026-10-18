from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class AIMetrics(QFrame):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("AI Metrics"))

        self.confidence = QLabel("--")
        self.strategy = QLabel("--")
        self.side = QLabel("--")

        layout.addWidget(self.confidence)
        layout.addWidget(self.strategy)
        layout.addWidget(self.side)

    def update_metrics(self, ai):

        self.confidence.setText(
            f"Confidence : {ai.confidence:.1f}%"
        )

        self.strategy.setText(
            f"Strategy : {ai.strategy}"
        )

        self.side.setText(
            f"Decision : {ai.side}"
        )
