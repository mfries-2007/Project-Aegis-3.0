from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout


class PositionIntelligence(QFrame):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.addWidget(QLabel("Position Evaluation"))

        self.status = QLabel("--")
        self.message = QLabel("--")

        layout.addWidget(self.status)
        layout.addWidget(self.message)

    def update_position(self, ai):

        self.status.setText(
            ai.position_status
        )

        self.message.setText(
            ai.position_message
        )
