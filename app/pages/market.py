from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QVBoxLayout

from app.widgets.market.chart_widget import ChartWidget
from app.widgets.market.orderbook_widget import OrderBookWidget
from app.widgets.market.watchlist_widget import WatchlistWidget
from app.widgets.market.trades_widget import TradesWidget


class MarketPage(QWidget):

    def __init__(self):

        super().__init__()

        root = QHBoxLayout(self)

        root.setContentsMargins(15, 15, 15, 15)

        root.setSpacing(15)

        self.watchlist = WatchlistWidget()

        root.addWidget(
            self.watchlist,
            1,
        )

        center = QVBoxLayout()

        self.chart = ChartWidget()

        self.trades = TradesWidget()

        center.addWidget(
            self.chart,
            7,
        )

        center.addWidget(
            self.trades,
            3,
        )

        root.addLayout(
            center,
            6,
        )

        self.orderbook = OrderBookWidget()

        root.addWidget(
            self.orderbook,
            2,
        )