from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout
from PySide6.QtCore import Qt


class TradeQualityPanel(QFrame):

    def __init__(self):

        super().__init__()

        self.setFrameShape(QFrame.StyledPanel)

        layout = QVBoxLayout(self)

        title = QLabel("TRADE QUALITY")
        title.setAlignment(Qt.AlignCenter)

        self.score = QLabel("--")
        self.score.setAlignment(Qt.AlignCenter)

        self.grade = QLabel("--")
        self.grade.setAlignment(Qt.AlignCenter)

        layout.addWidget(title)
        layout.addWidget(self.score)
        layout.addWidget(self.grade)

    def update_panel(self, ai):

        self.score.setText(
            f"{ai.trade_quality}%"
        )

        self.grade.setText(
            ai.trade_grade
        )
