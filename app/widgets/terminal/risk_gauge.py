from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class RiskGauge(QFrame):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Risk Score"))

        self.value = QLabel("--")

        layout.addWidget(self.value)

    def update_risk(self, ai):

        self.value.setText(
            f"{ai.risk_score:.1f}%"
        )
