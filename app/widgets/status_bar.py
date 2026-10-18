from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QHBoxLayout,
)


class StatusBar(QFrame):

    def __init__(self):

        super().__init__()

        self.setFixedHeight(32)

        layout = QHBoxLayout(self)

        layout.setContentsMargins(12, 0, 12, 0)

        self.label = QLabel(
            "SDK ✓   Indicators ✓   Intelligence ✓   Ready"
        )

        layout.addWidget(self.label)

        layout.addStretch()
