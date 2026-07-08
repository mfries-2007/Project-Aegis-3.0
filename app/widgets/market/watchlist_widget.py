from PySide6.QtWidgets import QListWidget


class WatchlistWidget(QListWidget):

    def __init__(self):

        super().__init__()

        self.addItems(

            [

                "BTCUSDT",

                "ETHUSDT",

                "SOLUSDT",

                "BNBUSDT",

                "XRPUSDT",

            ]

        )