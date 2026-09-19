"""
Professional Order Book
"""

from ui import theme as ui_theme
from PySide6.QtCore import Qt
from PySide6.QtCore import QTimer

from PySide6.QtWidgets import QWidget
from PySide6.QtWidgets import QLabel
from PySide6.QtWidgets import QVBoxLayout
from PySide6.QtWidgets import QHBoxLayout
from PySide6.QtWidgets import QScrollArea
from PySide6.QtWidgets import ( 
    QPushButton,
    QComboBox,
)

from app.widgets.market.orderbook_row import OrderBookRow
from app.widgets.market.price_separator import PriceSeparator

from app.services.orderbook_service import OrderBookService


class OrderBookWidget(QWidget):

    ROWS = 15

    def __init__(self):

        super().__init__()

        self.service = OrderBookService()

        root = QVBoxLayout(self)

        root.setContentsMargins(
            8,
            8,
            8,
            8,
        )

        title = QLabel("ORDER BOOK")

        title.setAlignment(Qt.AlignCenter)

        font = title.font()

        font.setPointSize(13)

        font.setBold(True)

        title.setFont(font)

        root.addWidget(title) 

        # ======================================
        # VIEW MODE BUTTONS
        # ======================================

        controls = QHBoxLayout()

        self.mode = "both"

        self.btn_both = QPushButton("Both")
        self.btn_buy = QPushButton("Buy")
        self.btn_sell = QPushButton("Sell")

        for b in (
            self.btn_both,
            self.btn_buy,
            self.btn_sell,
        ):
            b.setCheckable(True)

        self.btn_both.setChecked(True)

        controls.addWidget(self.btn_both)
        controls.addWidget(self.btn_buy)
        controls.addWidget(self.btn_sell)

        self.btn_both.clicked.connect(
            lambda: self.change_mode("both")
        )

        self.btn_buy.clicked.connect(
            lambda: self.change_mode("buy")
        )

        self.btn_sell.clicked.connect(
            lambda: self.change_mode("sell")
        )

        controls.addStretch()

        depth_label = QLabel("Depth")

        controls.addWidget(depth_label)

        self.depth = QComboBox()

        self.depth.addItems(

            [

                "10",

                "25",

                "50",

                "100",

            ]

        )

        self.depth.setCurrentText("25")

        controls.addWidget(self.depth)

        root.addLayout(controls)

        # -----------------------
        # Column Header
        # -----------------------

        header = QWidget()

        h = QHBoxLayout(header)

        h.setContentsMargins(
            8,
            0,
            8,
            0,
        )

        price = QLabel("Price")

        lots = QLabel("Size")

        btc = QLabel("Total")

        price.setAlignment(Qt.AlignLeft)

        lots.setAlignment(Qt.AlignCenter)

        btc.setAlignment(Qt.AlignRight)

        style = "color:%s;font-weight:bold;" % ui_theme.theme().color("text_dim")

        price.setStyleSheet(style)

        lots.setStyleSheet(style)

        btc.setStyleSheet(style)

        h.addWidget(price, 4)

        h.addWidget(lots, 2)

        h.addWidget(btc, 3)

        root.addWidget(header)

        # -----------------------
        # SELL TITLE
        # -----------------------

        sell_title = QLabel("SELL")

        sell_title.setAlignment(Qt.AlignCenter)

        sell_title.setStyleSheet(
            "color:%s;font-weight:bold;" % ui_theme.theme().color("sell")
        )

        root.addWidget(sell_title)

        self.sell_container = QWidget()

        self.sell_layout = QVBoxLayout(
            self.sell_container
        )

        self.sell_layout.setSpacing(1)

        self.sell_layout.setContentsMargins(
            0,
            0,
            0,
            0,
        )

        self.sell_rows = []

        for _ in range(self.ROWS):

            row = OrderBookRow("sell")

            self.sell_rows.append(row)

            self.sell_layout.addWidget(row)
                    # -----------------------
        # SELL SCROLL AREA
        # -----------------------

        sell_scroll = QScrollArea()

        sell_scroll.setWidgetResizable(True)

        sell_scroll.setWidget(self.sell_container)

        root.addWidget(sell_scroll, 5)

        # -----------------------
        # PRICE SEPARATOR
        # -----------------------

        self.separator = PriceSeparator()

        root.addWidget(self.separator)

        # -----------------------
        # BUY TITLE
        # -----------------------

        buy_title = QLabel("BUY")

        buy_title.setAlignment(Qt.AlignCenter)

        buy_title.setStyleSheet(
            "color:%s;font-weight:bold;" % ui_theme.theme().color("buy")
        )

        root.addWidget(buy_title)

        self.buy_container = QWidget()

        self.buy_layout = QVBoxLayout(
            self.buy_container
        )

        self.buy_layout.setSpacing(1)

        self.buy_layout.setContentsMargins(
            0,
            0,
            0,
            0,
        )

        self.buy_rows = []

        for _ in range(self.ROWS):

            row = OrderBookRow("buy")

            self.buy_rows.append(row)

            self.buy_layout.addWidget(row)

        buy_scroll = QScrollArea()

        buy_scroll.setWidgetResizable(True)

        buy_scroll.setWidget(self.buy_container)

        root.addWidget(buy_scroll, 5)

        # -----------------------
        # LIVE UPDATE TIMER
        # -----------------------
        self.last_mid = None

        self.setStyleSheet(
            """
QWidget {
    background-color: %s;
    color: %s;
    font-size: 11px;
}
QScrollArea {
    border: none;
}
"""
            % (
                ui_theme.theme().color("base"),
                ui_theme.theme().color("text"),
            )
        )

    def update_orderbook(self, book):
        try:
            depth = int(self.depth.currentText())
            bids = book.get("buy", [])[:depth]
            asks = book.get("sell", [])[:depth]

            if not bids or not asks:
                return

            asks = list(reversed(asks))

            # ---------------- BUY ----------------
            running = 0.0
            for row, order in zip(self.buy_rows, bids):
                price = float(order["price"])
                size = float(order["size"])
                running += size
                row.set_data(price, size, running)

            # ---------------- SELL ----------------
            running = 0.0
            for row, order in zip(self.sell_rows, asks):
                price = float(order["price"])
                size = float(order["size"])
                running += size
                row.set_data(price, size, running)

            best_bid = float(bids[0]["price"])
            best_ask = float(asks[-1]["price"])
            mid = (best_bid + best_ask) / 2
            spread = best_ask - best_bid
            self.separator.set_price(mid, spread)

        except Exception as e:
            print("OrderBook:", e)

    def change_mode(self, mode):
        self.mode = mode

        self.btn_both.setChecked(mode == "both")

        self.btn_buy.setChecked(mode == "buy")

        self.btn_sell.setChecked(mode == "sell")

        self.sell_container.setVisible(mode != "buy")

        self.separator.setVisible(mode == "both")

        self.buy_container.setVisible(mode != "sell")
