from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QListWidget,
    QListWidgetItem,
)


class Sidebar(QListWidget):

    changed = Signal(int)

    def __init__(self):

        super().__init__()

        self.setFixedWidth(220)

        self.setSpacing(4)

        pages = [

            "📊 Dashboard",

            "📈 Market",

            "💼 Portfolio",

            "🧪 Paper Trading",

            "📉 Analytics",

            "📒 Journal",

            "⚙ Settings",

        ]

        for page in pages:

            QListWidgetItem(page, self)

        self.currentRowChanged.connect(
            self.changed.emit
        )

        self.setCurrentRow(0)