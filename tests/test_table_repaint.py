"""The diff-based table repaint must be a true no-op on unchanged data.

Every terminal panel rebuilt its whole table on every 3 s refresh, even
when nothing had changed — `StrategyEfficiencyPanel` alone allocated
112 `QTableWidgetItem`s per tick. `render_rows()` compares the
intended cells against what is already painted and writes only the
differences.

These tests pin the property that makes it worth having: identical
input does ZERO Qt work. If a future change starts writing anyway,
the optimisation is gone and the "laggy / constantly refreshing"
complaint returns, so the no-op is asserted rather than assumed.

They also pin the case a text-only diff silently gets WRONG: a cell
whose text is unchanged but whose colour changed (a PnL crossing zero,
a gate verdict flipping PASS -> FAIL) must still be repainted.
"""

import pytest

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QTableWidget

from app.widgets.terminal.table_repaint import render_rows


@pytest.fixture(scope="module")
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture()
def table(app):
    widget = QTableWidget()
    widget.setColumnCount(3)
    widget.setRowCount(0)
    return widget


ROWS = [
    ["BTCUSD", "BUY", "+12.50"],
    ["ETHUSD", "SELL", "-3.25"],
]


def test_first_render_writes(table):
    assert render_rows(table, ROWS) is True
    assert table.rowCount() == 2
    assert table.item(0, 0).text() == "BTCUSD"
    assert table.item(1, 2).text() == "-3.25"


def test_identical_rows_do_no_work(table):
    render_rows(table, ROWS)
    written = render_rows(table, [list(row) for row in ROWS])
    assert written is False, (
        "unchanged data must not touch a single cell — this is the "
        "entire point of the helper"
    )


def test_same_list_object_short_circuits(table):
    render_rows(table, ROWS)
    assert render_rows(table, ROWS) is False


def test_changed_text_is_written(table):
    render_rows(table, ROWS)
    changed = [list(ROWS[0]), ["ETHUSD", "BUY", "+99.00"]]
    assert render_rows(table, changed) is True
    assert table.item(1, 2).text() == "+99.00"


def test_added_and_removed_rows(table):
    render_rows(table, ROWS)
    render_rows(table, ROWS[:1])
    assert table.rowCount() == 1
    render_rows(table, ROWS)
    assert table.rowCount() == 2
    assert table.item(1, 0).text() == "ETHUSD"


def test_emptying_the_table(table):
    render_rows(table, ROWS)
    assert render_rows(table, []) is True
    assert table.rowCount() == 0


def test_colour_change_is_detected_even_when_text_is_identical(table):
    """The case a text-only diff gets wrong."""
    green = "#7de0b8"
    red = "#ff8fa8"

    render_rows(
        table,
        ROWS,
        cell_options=[[None, {"color": green}, None], [None, {"color": green}, None]],
    )
    assert table.item(0, 1).foreground().color().name().lower() == green

    written = render_rows(
        table,
        ROWS,
        cell_options=[[None, {"color": red}, None], [None, {"color": green}, None]],
    )
    assert written is True, "a verdict flip must repaint"
    assert table.item(0, 1).foreground().color().name().lower() == red


def test_unchanged_colour_does_not_rewrite(table):
    green = "#7de0b8"
    options = [[None, {"color": green}, None], [None, {"color": green}, None]]
    render_rows(table, ROWS, cell_options=options)
    assert render_rows(table, ROWS, cell_options=options) is False


def test_alignment_and_tooltip_are_applied(table):
    render_rows(
        table,
        ROWS,
        cell_options=[
            [{"align": Qt.AlignCenter}, {"tooltip": "hello"}, None],
            [None, None, None],
        ],
    )
    assert table.item(0, 0).textAlignment() == Qt.AlignCenter
    assert table.item(0, 1).toolTip() == "hello"


def test_tooltip_change_is_written(table):
    render_rows(table, ROWS, cell_options=[[{"tooltip": "a"}, None, None], [None] * 3])
    written = render_rows(
        table, ROWS, cell_options=[[{"tooltip": "b"}, None, None], [None] * 3]
    )
    assert written is True
    assert table.item(0, 0).toolTip() == "b"


def test_colour_case_is_insensitive(table):
    """'#7DE0B8' and '#7de0b8' are the same colour, so no repaint.

    Qt's QColor normalises case, so comparing the raw strings would
    repaint on a case flip alone. The helper compares what Qt actually
    resolved, so this is genuinely a no-op.
    """
    upper = [[{"color": "#7DE0B8"}, None, None], [None] * 3]
    lower = [[{"color": "#7de0b8"}, None, None], [None] * 3]
    render_rows(table, ROWS, cell_options=upper)
    assert render_rows(table, ROWS, cell_options=lower) is False


def test_unparseable_colour_does_not_crash(table):
    """Defensive: a bad colour string must not raise.

    Every real caller passes ui_theme.theme().color(), which is a
    '#rrggbb' string, so this is insurance rather than a live path -
    but a panel that dies on a cosmetic detail is worse than one that
    paints the wrong shade.
    """
    render_rows(table, ROWS, cell_options=[[{"color": "not-a-colour"}, None, None], [None] * 3])
    render_rows(table, ROWS)


def test_missing_options_are_tolerated(table):
    """Callers must not have to supply decoration for every cell."""
    render_rows(table, ROWS, cell_options=[[{"color": "#7de0b8"}], []])
    render_rows(table, ROWS)
    assert render_rows(table, ROWS) is False
