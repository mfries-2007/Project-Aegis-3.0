from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout
from PySide6.QtCore import Qt


class ExitSignalPanel(QFrame):

    def __init__(self):

        super().__init__()

        self.setFrameShape(QFrame.StyledPanel)

        layout = QVBoxLayout(self)

        title = QLabel("EXIT SIGNAL")
        title.setAlignment(Qt.AlignCenter)

        self.signal = QLabel("--")
        self.signal.setAlignment(Qt.AlignCenter)

        layout.addWidget(title)
        layout.addWidget(self.signal)

    def update_panel(self, ai):

        self.signal.setText(
            ai.exit_signal
        )
