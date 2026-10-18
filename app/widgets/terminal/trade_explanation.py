from PySide6.QtWidgets import (
    QFrame,
    QLabel,
    QVBoxLayout,
)


class TradeExplanation(QFrame):

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        layout.addWidget(
            QLabel("AI Explanation")
        )

        self.text = QLabel("--")
        self.text.setWordWrap(True)

        layout.addWidget(self.text)

    def update_explanation(self, ai):

        if ai.reasons:

            self.text.setText(
                "\n".join(
                    f"• {r}" for r in ai.reasons
                )
            )

        else:

            self.text.setText(
                "No explanation available."
            )
