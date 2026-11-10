"""Tests for the explicit terminal live-order review gate."""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from execution.live_scope import price_precision, ticket_phrase


def test_ticket_phrase_uses_each_venue_price_precision():
    assert price_precision("XRPUSD") == 4
    assert ticket_phrase(
        "DOGEUSD", "BUY", 1, 0.123456, 0.123455, 0.123789
    ) == "CONFIRM DOGEUSD BUY 1L @0.123456 SL0.123455 TP0.123789"


@pytest.fixture(scope="module")
def qapp():
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])


def test_dialog_requires_the_exact_phrase_and_expires(qapp):
    from app.services.execution_safety_service import execution_safety_service
    from app.widgets.terminal.live_order_dialog import LiveOrderDialog

    ticket = {
        "symbol": "XRPUSD",
        "side": "BUY",
        "lots": 1,
        "entry": 1.3006,
        "stop_loss": 1.2967,
        "take_profit": 1.3119,
        "trade_mode": "SWING",
        "strategy": "XRP Order Block",
    }
    phrase = ticket_phrase(
        ticket["symbol"], ticket["side"], ticket["lots"],
        ticket["entry"], ticket["stop_loss"], ticket["take_profit"],
    )
    dialog = LiveOrderDialog(
        ticket, phrase, execution_safety_service.live_order_price_precision("XRPUSD")
    )
    assert not dialog.place_button.isEnabled()
    dialog.confirmation.setText(phrase + " ")
    assert dialog.place_button.isEnabled()
    dialog.confirmation.setText("CONFIRM XRPUSD BUY 1L")
    assert not dialog.place_button.isEnabled()
    dialog._seconds_remaining = 1
    dialog._tick_expiry()
    assert not dialog.confirmation.isEnabled()
    assert not dialog.place_button.isEnabled()
    assert "expired" in dialog.expiry_label.text().lower()
    dialog.close()
