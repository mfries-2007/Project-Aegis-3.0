"""
Dashboard Grid
"""

from PySide6.QtCore import QThread, QTimer
from PySide6.QtWidgets import QWidget, QGridLayout

from app.widgets.metric_card import MetricCard
from app.workers.market_worker import MarketWorker


class DashboardGrid(QWidget):

    def __init__(self):

        super().__init__()

        layout = QGridLayout(self)

        layout.setSpacing(18)

        # --------------------------------------------------
        # Dashboard Cards
        # --------------------------------------------------

        self.price = MetricCard(
            "Market Price",
            "--",
        )

        self.signal = MetricCard(
            "AI Signal",
            "WAIT",
        )

        self.score = MetricCard(
            "AI Score",
            "0",
        )

        self.balance = MetricCard(
            "Paper Balance",
            "$10,000",
        )

        self.rsi = MetricCard(
            "RSI",
            "--",
        )

        self.macd = MetricCard(
            "MACD Histogram",
            "--",
        )

        layout.addWidget(self.price, 0, 0)
        layout.addWidget(self.signal, 0, 1)
        layout.addWidget(self.score, 0, 2)

        layout.addWidget(self.balance, 1, 0)
        layout.addWidget(self.rsi, 1, 1)
        layout.addWidget(self.macd, 1, 2)

        # --------------------------------------------------
        # Background Thread
        # --------------------------------------------------

        self.thread = QThread()

        self.worker = MarketWorker()

        self.worker.moveToThread(self.thread)

        self.worker.updated.connect(
            self.update_cards
        )

        self.worker.failed.connect(
            self.on_error
        )

        self.thread.start()

        # --------------------------------------------------
        # Refresh Timer
        # --------------------------------------------------

        self.timer = QTimer(self)

        self.timer.timeout.connect(
            self.worker.update
        )

        self.timer.start(5000)

        # Initial refresh

        QTimer.singleShot(
            0,
            self.worker.update,
        )

    def update_cards(
        self,
        result,
    ):

        self.price.setValue(
            f"${result['price']:.2f}"
        )

        self.balance.setValue(
            "$10,000"
        )

        indicators = result["indicators"]

        analysis = result["analysis"]

        rsi = indicators.get("rsi14")

        if rsi is not None:

            self.rsi.setValue(
                f"{rsi:.2f}"
            )

        macd = indicators.get("macd")

        if (
            macd
            and macd.get("histogram") is not None
        ):

            self.macd.setValue(
                f"{macd['histogram']:.4f}"
            )

        self.score.setValue(
            str(
                analysis["score"]
            )
        )

        self.signal.setValue(
            analysis["recommendation"]
        )

    def on_error(
        self,
        message,
    ):

        print(
            "Dashboard Worker:",
            message,
        )

    def closeEvent(self, event):

     self.timer.stop()

     self.worker.stop()

     self.worker.deleteLater()

     self.thread.quit()

     if not self.thread.wait(3000):

        self.thread.requestInterruption()

        self.thread.quit()

        self.thread.wait()

     self.thread.deleteLater()

     event.accept()
