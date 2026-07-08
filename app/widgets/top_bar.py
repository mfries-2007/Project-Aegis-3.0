from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QLabel,
    QFrame,
    QHBoxLayout,
    QWidget,
)
from PySide6.QtCore import QTimer
from datetime import datetime

class TopBar(QFrame):

    def __init__(self):

        super().__init__()

        self.setFixedHeight(55)

        layout = QHBoxLayout(self)

        layout.setContentsMargins(20, 0, 20, 0)

        title = QLabel("AEGIS Trading Terminal")

        title.setObjectName("title")

        layout.addWidget(title)

        layout.addStretch()

        self.market = QLabel("BTCUSDT")

        self.market.setObjectName("badge")

        layout.addWidget(self.market)

        self.connection = QLabel("● Connected")

        self.connection.setObjectName("connected")

        layout.addWidget(self.connection)

        self.clock = QLabel("--:--:--")

        layout.addWidget(self.clock)

        self.timer = QTimer()
        self.timer.timeout.connect(self.update_clock)
        self.timer.start(1000)

    def update_clock(self):
        self.clock.setText(datetime.now().strftime("%H:%M:%S"))
