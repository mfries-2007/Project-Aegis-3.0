from PySide6.QtWidgets import QWidget, QHBoxLayout, QVBoxLayout

from app.widgets.market.candlestick_chart import CandlestickChart
from app.widgets.market.orderbook_widget import OrderBookWidget


class MarketWorkspace(QWidget):

    def __init__(self):

        super().__init__()

        root = QHBoxLayout(self)

        # LEFT SIDE (BIG CHART)
        left = QVBoxLayout()

        self.chart = CandlestickChart()

        left.addWidget(self.chart)

        # RIGHT SIDE (ORDERBOOK FIXED WIDTH)
        self.orderbook = OrderBookWidget()
        self.orderbook.setMaximumWidth(380)
        self.orderbook.setMinimumWidth(320)

        root.addLayout(left, stretch=4)
        root.addWidget(self.orderbook, stretch=1)