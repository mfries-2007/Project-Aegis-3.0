from PySide6.QtWidgets import QFrame,QVBoxLayout,QLabel


class EntryQualityPanel(QFrame):

    def __init__(self):

        super().__init__()

        layout=QVBoxLayout(self)

        layout.addWidget(QLabel("Entry Quality"))

        self.value=QLabel("--")

        layout.addWidget(self.value)

    def update_panel(self,ai):

        self.value.setText(ai.entry_quality)