from PySide6.QtWidgets import QFrame, QVBoxLayout


class Card(QFrame):

    def __init__(self):

        super().__init__()

        self.setObjectName("card")

        self.layout = QVBoxLayout(self)

        self.layout.setContentsMargins(18, 18, 18, 18)

        self.layout.setSpacing(10)
