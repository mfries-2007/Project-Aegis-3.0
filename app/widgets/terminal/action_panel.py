from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout
from PySide6.QtCore import Qt


class ActionPanel(QFrame):

    def __init__(self):

        super().__init__()

        self.setFrameShape(QFrame.StyledPanel)

        layout = QVBoxLayout(self)

        title = QLabel("RECOMMENDED ACTION")
        title.setAlignment(Qt.AlignCenter)

        self.action = QLabel("--")
        self.action.setAlignment(Qt.AlignCenter)

        layout.addWidget(title)
        layout.addWidget(self.action)

    def update_panel(self, ai):

        self.action.setText(
            ai.action
        )
