from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QVBoxLayout,
)


class SignalHistoryPanel(QFrame):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.addWidget(
            QLabel("Recent Signals")
        )

        self.labels = []

        for _ in range(10):

            lbl = QLabel("--")

            layout.addWidget(lbl)

            self.labels.append(lbl)

    def update_panel(self, ai):

        history = ai.signal_history

        for i, lbl in enumerate(self.labels):

            if i >= len(history):

                lbl.setText("--")

                continue

            item = history[i]

            lbl.setText(

                f"{item['time']} | "
                f"{item['signal']} | "
                f"{item['confidence']}% | "
                f"{item['price']:.2f}"

            )
