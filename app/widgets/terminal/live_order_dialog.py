"""A one-shot confirmation for a real terminal order."""

from PySide6.QtCore import QTimer, Qt
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QLabel,
    QLineEdit,
    QVBoxLayout,
)

from config.instruments import get_spec
from ui import theme as ui_theme


class LiveOrderDialog(QDialog):
    """Show the exact live ticket and require its per-order phrase."""

    def __init__(self, ticket, phrase, price_places, parent=None):
        super().__init__(parent)
        self._phrase = str(phrase)
        self._seconds_remaining = 30
        self.setWindowTitle("Review one live order")
        self.setMinimumWidth(480)

        layout = QVBoxLayout(self)
        warning = QLabel(
            "REAL MONEY: this submits one market order. A quote check "
            "allows at most one venue tick of drift; the fill can still "
            "move after that check."
        )
        warning.setWordWrap(True)
        warning.setStyleSheet(
            "color: %s; font-weight: 600;" % ui_theme.theme().color("warn")
        )
        layout.addWidget(warning)

        spec = get_spec(ticket["symbol"])
        fmt = f"{{:.{price_places}f}}"
        details = QFormLayout()
        details.addRow("Symbol", QLabel(ticket["symbol"]))
        details.addRow("Strategy", QLabel(ticket["strategy"]))
        details.addRow("Mode", QLabel(ticket["trade_mode"]))
        details.addRow("Side", QLabel(ticket["side"]))
        details.addRow(
            "Lots",
            QLabel(f"{ticket['lots']} ({spec.lot_size:g} {spec.contract_unit_currency} per lot)"),
        )
        details.addRow("Entry", QLabel(fmt.format(float(ticket["entry"]))))
        details.addRow("Stop", QLabel(fmt.format(float(ticket["stop_loss"]))))
        details.addRow("Target", QLabel(fmt.format(float(ticket["take_profit"]))))
        layout.addLayout(details)

        self.phrase_frame = QFrame()
        self.phrase_frame.setStyleSheet(
            "QFrame { background: %s; border: 1px solid %s; border-radius: 4px; }"
            % (
                ui_theme.theme().color("raised"),
                ui_theme.theme().color("border"),
            )
        )
        phrase_layout = QVBoxLayout(self.phrase_frame)
        phrase_layout.setContentsMargins(10, 8, 10, 8)
        phrase_title = QLabel("Type this exact phrase to place the order")
        self.phrase_label = QLabel(self._phrase)
        self.phrase_label.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse
        )
        self.phrase_label.setWordWrap(True)
        self.phrase_label.setStyleSheet(
            "font-family: %s; color: %s;"
            % (
                ui_theme.NUMERIC_FONT_FAMILY,
                ui_theme.theme().color("accent"),
            )
        )
        phrase_layout.addWidget(phrase_title)
        phrase_layout.addWidget(self.phrase_label)
        layout.addWidget(self.phrase_frame)

        self.confirmation = QLineEdit()
        self.confirmation.setPlaceholderText("Enter the phrase shown above")
        self.confirmation.textChanged.connect(self._sync_confirmation)
        layout.addWidget(self.confirmation)

        self.expiry_label = QLabel("Ticket expires in 30 seconds.")
        layout.addWidget(self.expiry_label)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.place_button = buttons.addButton(
            "Place live order", QDialogButtonBox.ButtonRole.AcceptRole
        )
        self.place_button.setEnabled(False)
        self.place_button.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

        self._expiry_timer = QTimer(self)
        self._expiry_timer.setInterval(1000)
        self._expiry_timer.timeout.connect(self._tick_expiry)
        self._expiry_timer.start()

    def _sync_confirmation(self, text):
        self.place_button.setEnabled(
            self._seconds_remaining > 0 and text.strip() == self._phrase
        )

    def _tick_expiry(self):
        self._seconds_remaining -= 1
        if self._seconds_remaining <= 0:
            self._expiry_timer.stop()
            self.confirmation.clear()
            self.confirmation.setEnabled(False)
            self.place_button.setEnabled(False)
            self.expiry_label.setText(
                "Ticket expired. Close this review and request a fresh one."
            )
            return
        self.expiry_label.setText(
            f"Ticket expires in {self._seconds_remaining} seconds."
        )
