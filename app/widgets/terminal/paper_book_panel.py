"""PAPER BOOK panel (2026-11-15).

The terminal could show the paper balance and a closed-trade list, but not
the three things an operator asks when nothing is happening:

  * how long has this book been running,
  * which symbols and strategies are actually cleared to trade it,
  * what is stopping entries -- measured, not guessed.

Everything here comes from files (see app/services/paper_book_service.py),
so the panel keeps working when the exchange is unreachable. The build runs
on a worker thread: the first one walks the strategy roster and costs ~8 s
on real Windows filesystem stats, and that must not land on the paint
thread.
"""

import threading

from PySide6.QtCore import QTimer, Signal, Slot
from PySide6.QtWidgets import QLabel, QTextBrowser, QVBoxLayout, QWidget

from app.services.paper_book_service import snapshot
from ui import theme as ui_theme

REFRESH_MS = 60_000


def _money(value):
    return "--" if value is None else f"${float(value):,.2f}"


def _short(names, limit=3):
    if not names:
        return "none"
    shown = ", ".join(names[:limit])
    return shown if len(names) <= limit else f"{shown} +{len(names) - limit}"


class PaperBookPanel(QWidget):
    """Days running, approved roster, and the measured reason for standing flat."""

    ready = Signal(object)

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Paper Book")
        self.setObjectName("paper_book_panel")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 6, 8, 6)
        layout.setSpacing(4)

        title = QLabel("PAPER BOOK")
        title.setStyleSheet(
            "font-weight:bold; color:%s;" % ui_theme.theme().color("accent")
        )
        layout.addWidget(title)

        self.body = QTextBrowser()
        self.body.setOpenExternalLinks(False)
        self.body.setLineWrapMode(QTextBrowser.WidgetWidth)
        self.body.setMaximumHeight(190)
        layout.addWidget(self.body)

        self._building = False
        self.ready.connect(self._apply)

        self._timer = QTimer(self)
        self._timer.setInterval(REFRESH_MS)
        self._timer.timeout.connect(self.refresh)
        self._timer.start()

        self.refresh()

    # -------------------------------------------------
    # Build off the GUI thread
    # -------------------------------------------------

    def refresh(self):
        """One build in flight at a time; test the same way as the phase panel."""
        if self._building:
            return
        self._building = True
        threading.Thread(
            target=self._build, name="paper-book", daemon=True
        ).start()

    def _build(self):
        try:
            payload = (snapshot(), None)
        except Exception as error:  # noqa: BLE001 - panel must survive
            payload = (None, str(error))
        finally:
            self._building = False
        self.ready.emit(payload)

    @Slot(object)
    def _apply(self, payload):
        data, error = payload
        if error or data is None:
            self.body.setHtml(
                "<p style='color:%s;'>Paper book unavailable: %s</p>"
                % (ui_theme.theme().color("loss"), error or "no data")
            )
            return
        self.body.setHtml(self._render(data))

    # -------------------------------------------------
    # Rendering
    # -------------------------------------------------

    def _render(self, data):
        theme = ui_theme.theme()
        dim = theme.color("text_dim")
        loss = theme.color("loss")
        gain = theme.color("gain")
        lines = []

        days = data.get("days")
        since = data.get("since")
        if days is None:
            lines.append(
                f"<b>running</b> unknown -- no trades or ticks on record"
            )
        else:
            lines.append(
                "<b>running %.1f days</b> &nbsp;<span style='color:%s;'>"
                "since %s UTC</span>"
                % (days, dim, since.strftime("%Y-%m-%d %H:%M"))
            )

        lines.append(
            "capital base %s &nbsp; balance %s &nbsp; realised "
            "<span style='color:%s;'>%s</span> &nbsp; open %s &nbsp; closed %s"
            % (
                _money(data.get("capital_base")),
                _money(data.get("balance")),
                loss if (data.get("realised") or 0) < 0 else gain,
                _money(data.get("realised")),
                data.get("open"),
                data.get("closed"),
            )
        )

        last = data.get("last_tick")
        ticks = data.get("ticks") or 0
        entered = data.get("entered") or 0
        refused_pct = (100.0 * (data.get("refused") or 0) / ticks) if ticks else 0.0
        lines.append(
            "ticks %s &nbsp; entered <b>%s</b> &nbsp; refused %s (%.1f%%)"
            "&nbsp; <span style='color:%s;'>last %s</span>"
            % (
                f"{ticks:,}",
                entered,
                data.get("refused"),
                refused_pct,
                dim,
                last.strftime("%H:%M:%S") if last else "never",
            )
        )

        median = data.get("median_confidence")
        floor = data.get("floor")
        if median is not None and floor:
            lines.append(
                "median confidence <b>%s</b> vs admission floor <b>%s</b>"
                " &nbsp;<span style='color:%s;'>the floor is the first wall</span>"
                % (median, floor, dim)
            )

        lines.append(
            "<span style='color:%s;'>APPROVED FOR PAPER (config gate)</span>"
            % dim
        )
        approved = data.get("approved") or {}
        if not approved:
            lines.append("&nbsp;&nbsp;no symbols evaluated yet")
        for symbol in sorted(approved):
            modes = approved[symbol]
            lines.append(
                "&nbsp;&nbsp;<b>%s</b> &nbsp; SCALP: %s &nbsp;|&nbsp; SWING: %s"
                % (
                    symbol,
                    _short(modes.get("SCALP")),
                    _short(modes.get("SWING")),
                )
            )

        gates = data.get("gates") or {}
        if gates:
            lines.append(
                "<span style='color:%s;'>WHAT IS STOPPING ENTRIES</span>" % dim
            )
            for gate, count in gates.most_common(3):
                share = (100.0 * count / ticks) if ticks else 0.0
                lines.append(
                    "&nbsp;&nbsp;%-46s %6s (%.1f%%)" % (gate, f"{count:,}", share)
                )

        per_symbol = data.get("per_symbol") or {}
        if per_symbol:
            parts = [
                "%s %s/%s" % (sym, info.get("entered", 0), info.get("ticks", 0))
                for sym, info in sorted(per_symbol.items())
            ]
            lines.append(
                "<span style='color:%s;'>entered/ticks per symbol:</span> %s"
                % (dim, " &nbsp; ".join(parts))
            )

        return "<br>".join(lines)
