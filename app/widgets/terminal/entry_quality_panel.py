from PySide6.QtWidgets import QFrame, QLabel, QVBoxLayout
from PySide6.QtCore import Qt


class EntryQualityPanel(QFrame):

    def __init__(self):

        super().__init__()

        self.setFrameShape(QFrame.StyledPanel)

        layout = QVBoxLayout(self)

        title = QLabel("ENTRY QUALITY")
        title.setAlignment(Qt.AlignCenter)

        self.value = QLabel("--")
        self.value.setAlignment(Qt.AlignCenter)

        layout.addWidget(title)
        layout.addWidget(self.value)

    def update_panel(self, ai):

        self.value.setText(
            ai.entry_quality
        )
