from PySide6.QtWidgets import QListWidget

from app.services.symbol_service import symbol_service


class WatchlistWidget(QListWidget):

    def __init__(self):

        super().__init__()

        self.addItems(symbol_service.available())
