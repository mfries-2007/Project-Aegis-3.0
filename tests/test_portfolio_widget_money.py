"""The portfolio panel's money cards are pinned here.

`money()` is the one formatter the terminal money cards share. The
format is deliberate: a negative renders `-$12.34`, never Python's
default `$-12.34`, a missing reading renders `--`, and a real zero
renders `$0.00`. All three are easy to "simplify" back into an f-string
at the call site, so both the formatter and the widget that consumes it
are asserted here.
"""

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from app.models.portfolio_state import PortfolioState
from app.widgets.terminal.money_format import money


def test_negative_puts_the_sign_before_the_currency_symbol():
    assert money(-0.07) == "-$0.07"
    assert money(-12.34) == "-$12.34"
    assert money(-1234.5) == "-$1,234.50"


def test_none_renders_as_no_reading():
    assert money(None) == "--"


def test_zero_is_a_real_zero_reading():
    assert money(0) == "$0.00"
    assert money(0.0) == "$0.00"


def _widget():
    from PySide6.QtWidgets import QApplication

    QApplication.instance() or QApplication([])
    from app.widgets.terminal.portfolio import PortfolioWidget

    return PortfolioWidget()


def test_negative_realized_unrealized_and_margin_render_signed_in_front():
    widget = _widget()

    widget.update_portfolio(
        PortfolioState(
            balance=1200.0,
            equity=1150.0,
            margin=-12.34,
            unrealized_pnl=-0.07,
            realized_pnl=-1234.5,
        )
    )

    assert widget.realized.value.text() == "-$1,234.50"
    assert widget.unrealized.value.text() == "-$0.07"
    assert widget.margin.value.text() == "-$12.34"
    # Positive cards keep the plain form and the zero/None forms are not
    # borrowed by the negative path.
    assert widget.equity.value.text() == "$1,150.00"
    assert widget.balance.value.text() == "$1,200.00"


def test_missing_reading_renders_dashes_not_a_fake_zero():
    widget = _widget()

    widget.update_portfolio(
        PortfolioState(
            balance=-5.0,
            equity=-5.0,
            margin=-5.0,
            unrealized_pnl=-5.0,
            realized_pnl=-5.0,
            available=False,
        )
    )

    assert widget.realized.value.text() == "--"
    assert widget.unrealized.value.text() == "--"
    assert widget.margin.value.text() == "--"
