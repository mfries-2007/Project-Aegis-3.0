"""Diff-based repainting for QTableWidget panels.

THE PROBLEM (measured 2026-10-02)
--------------------------------
Every terminal panel rebuilt its whole table on every refresh. The
terminal refreshes every 3 s, and `StrategyEfficiencyPanel` alone did
`setRowCount()` plus 14 x 8 = 112 fresh `QTableWidgetItem`
allocations plus a full relayout and repaint - on every tick, even
when not one number had moved. Three more panels did the same:
funnel, maker trial, positions.

The operator described the symptom as "the app keeps refreshing and
is laggy". Constant relayout plus constant repaint of unchanged
content is a large part of that.

THE FIX
-------
`render_rows()` compares the intended cells against what is already
painted and touches only the differences. Identical input does zero
Qt work at all.

Why a shared helper rather than a copy in each panel: the first
version of this was hand-rolled inside one panel, which meant the
next panel to need it would copy it and drift. The comparison is the
subtle part (it has to compare VALUES, not item identity, because Qt
recycles items), so it lives in one place with one set of tests.

Colours are compared too. A cell whose text is unchanged but whose
colour changed - a PnL crossing zero, a decay verdict flipping - must
still be repainted, which is exactly the case a text-only diff misses.
"""

from PySide6.QtGui import QColor
from PySide6.QtWidgets import QTableWidgetItem


def render_rows(table, rows, cell_options=None):
    """Paint `rows` into `table`, writing only what changed.

    `rows` is a sequence of sequences of cell text. Returns True when
    anything was written, False when the table was already correct -
    which is the case that matters, because it means the caller did no
    Qt work at all.

    `cell_options` is optional PER ROW, PER CELL decoration:
    `cell_options[r][c]` may be a dict with any of ``color`` (hex str),
    ``align`` (Qt alignment flag) and ``tooltip`` (str). Per-row rather
    than per-column because that is the shape every one of these panels
    actually has: a PnL colour or a gate verdict varies by the row's
    own numbers.

    Colour changes are diffed independently of text. A cell whose text is
    unchanged but whose colour changed - a PnL crossing zero, a decay
    verdict flipping PASS to FAIL - MUST be repainted, and a text-only
    diff silently misses exactly that case.

    An earlier version short-circuited on "the caller handed back the
    same list object". That was wrong and its own tests caught it: a
    caller that reuses one list while the OPTIONS change (a verdict
    flipping colour on an unchanged string) would be skipped entirely.
    The per-cell comparison is already cheap - a string compare - so
    there is nothing to buy and something real to lose.
    """
    table.setRowCount(len(rows))

    # A row-count change IS a repaint: clearing a table from 3 rows to
    # 0 does real Qt work even though no cell was touched. Reporting
    # that as "nothing written" would hide the one case where the
    # caller most needs to know the table moved.
    written = table.property("_painted_rowcount") != len(rows)
    table.setProperty("_painted_rowcount", len(rows))

    for r, values in enumerate(rows):
        row_options = (
            cell_options[r] if cell_options and r < len(cell_options) else []
        )
        for c, text in enumerate(values):
            option = row_options[c] if c < len(row_options) else None
            item = table.item(r, c)

            if item is None:
                item = QTableWidgetItem()
                table.setItem(r, c, item)
                written = True

            if item.text() != text:
                item.setText(text)
                written = True

            if not option:
                continue

            colour = option.get("color")
            if colour is not None:
                wanted = str(colour).lstrip("#").lower()
                if item.foreground().color().name().lstrip("#").lower() != wanted:
                    item.setForeground(QColor(colour))
                    written = True

            align = option.get("align")
            if align is not None and item.textAlignment() != align:
                item.setTextAlignment(align)
                written = True

            tooltip = option.get("tooltip")
            if tooltip is not None and item.toolTip() != tooltip:
                item.setToolTip(tooltip)
                written = True

    return written
