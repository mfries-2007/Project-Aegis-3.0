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

        self._items = {}

        for page in pages:

            item = QListWidgetItem(page, self)

            self._items[page] = item

        self.currentRowChanged.connect(
            self.changed.emit
        )

        self.setCurrentRow(0)

    def set_paper_page_enabled(self, enabled):

        item = self._items.get("🧪 Paper Trading")

        if item is None:
            return

        if enabled:

            item.setHidden(False)

            item.setFlags(
                item.flags() | Qt.ItemIsEnabled
            )

        else:

            item.setHidden(True)

            item.setFlags(
                item.flags() & ~Qt.ItemIsEnabled
            )
