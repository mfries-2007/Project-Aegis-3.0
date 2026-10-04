from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from config.strategy_config import enabled_roster
from ui import theme as ui_theme
from PySide6.QtWidgets import (
    QCheckBox,
    QWidget,
    QVBoxLayout,
    QLabel,
    QTableWidget,
    QTableWidgetItem,
    QHeaderView,
)


class StrategyEfficiencyPanel(QWidget):
    """Per strategy x mode (SCALP/SWING) closed-trade efficiency.

    The operator's answer to "which strategy took how many trades in
    scalp, in swing, at what PnL and win rate" — sourced from the paper
    engine's closed-trade store via PaperTradingEngine.strategy_efficiency(),
    rendered against the SELECTED SYMBOL's configured roster so every
    strategy that may trade the symbol shows, not only ones that traded.
    """

    def __init__(self):

        super().__init__()

        layout = QVBoxLayout(self)

        title = QLabel("STRATEGY EFFICIENCY")

        title.setStyleSheet(
            "font-size:15px;font-weight:bold;color:%s;"
            % ui_theme.theme().color("text")
        )

        layout.addWidget(title)

        # Declutter (operator ask): zero-trade strategies drown the rows
        # that matter. Hide them by default; one checkbox shows all.
        self.show_zero = QCheckBox("show strategies with 0 trades")
        self.show_zero.setChecked(False)
        self.show_zero.toggled.connect(
            lambda _checked: self.update_report(self._last_report)
        )
        layout.addWidget(self.show_zero)

        self.table = QTableWidget()

        self.table.setColumnCount(8)

        self.table.setHorizontalHeaderLabels([
            "Strategy",
            "Mode",
            "N",
            "WR%",
            "PnL",
            "Exp",
            "DD",
            "Trend",
        ])

        # READABILITY (operator, 2026-10-02): every column was
        # QHeaderView.Stretch, so all eight got an EQUAL 1/8 of a
        # narrow left column. "BTC Donchian Breakout" got the same
        # pixels as "Expectancy" and elided to "BTC Donchian…", which
        # is why the names could not be read.
        #
        # Now: the seven data columns are FIXED and tight, and Strategy
        # is the only Stretch, so it absorbs every spare pixel.
        # ResizeToContents was tried first and was still too greedy -
        # it sizes to the HEADER, so the word "Expectancy" alone cost
        # 124 px. Header text is abbreviated for the same reason.
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.Fixed)
        header.setSectionResizeMode(0, QHeaderView.Stretch)

        for column, width in ((1, 50), (2, 34), (3, 50), (4, 72),
                              (5, 60), (6, 56), (7, 60)):
            self.table.setColumnWidth(column, width)
        self.table.setMinimumWidth(420)

        self.table.verticalHeader().setVisible(False)

        self.table.setAlternatingRowColors(True)

        self.table.setEditTriggers(
            QTableWidget.NoEditTriggers
        )

        # Select rows, not individual cells: this panel is for reading,
        # not editing, and cell selection put a focus box on every row.
        self.table.setSelectionBehavior(QTableWidget.SelectRows)

        # Last painted cells, so a 3 s refresh that changed nothing does
        # not rebuild 14 x 8 = 112 QTableWidgetItems and force a full
        # relayout. See update_report.
        self._painted: list = []
        self._last_report: dict = {}

        layout.addWidget(self.table)

    def update_report(self, report):
        """Re-render only what changed.

        PERFORMANCE (2026-10-02): this ran on every 3 s terminal
        refresh and unconditionally did setRowCount() plus a fresh
        QTableWidgetItem for all 14 roster rows x 8 columns - 112 item
        allocations plus a full relayout and repaint, on every tick,
        even when not one number had moved. That constant repaint
        churn is a large part of the "app keeps refreshing / feels
        laggy" complaint.

        Now: build the intended cells, compare to what is on screen,
        and touch only the ones that differ. Same pixels on screen,
        a fraction of the Qt work.
        """
        cells = self._compose_cells(report)
        if cells == self._painted:
            return  # nothing moved - do not touch the widget at all

        self.table.setRowCount(len(cells))
        for r, (values, colors, tip) in enumerate(cells):
            for c, text in enumerate(values):
                item = self.table.item(r, c)
                if item is None:
                    item = QTableWidgetItem()
                    self.table.setItem(r, c, item)
                item.setText(text)
                if c in colors:
                    item.setForeground(QColor(colors[c]))
                if tip and c == 0:
                    # Hovering a row reveals the untruncated name, so a
                    # long label is never information you cannot get.
                    item.setToolTip(tip)
                elif c == 7:
                    item.setTextAlignment(Qt.AlignCenter)
        self._painted = cells

    def _compose_cells(self, report):

        self._last_report = report or {}
        rows = []

        # Roster-first (2026-09-27 operator spec): list EVERY strategy
        # configured for the selected symbol — BTC shows its roster,
        # ETH its own — with zeros where the store has no closed trades
        # yet, instead of only the strategies that already traded (the
        # old render listed store strays like "TEST").
        try:
            from app.services.symbol_service import symbol_service

            roster = enabled_roster(symbol_service.current())
        except Exception:  # noqa: BLE001 - panel must never die
            roster = []

        stats = self._last_report
        for strategy in roster:
            data = stats.get(strategy)
            if data is None:
                data = {
                    "total": {"trades": 0, "win_rate": 0.0,
                              "net_pnl": 0.0, "expectancy": 0.0,
                              "max_drawdown": 0.0},
                    "sessions": {},
                    "decay": {},
                }
            total = data.get("total") or {}
            sessions = data.get("sessions") or {}
            decay = data.get("decay") or {}
            verdict = decay.get("verdict", "")
            for mode, metrics in sorted(sessions.items()):
                rows.append((
                    strategy,
                    str(mode).upper(),
                    metrics,
                    verdict,
                ))
            if not sessions and total:
                rows.append((strategy, "-", total, verdict))

        # Store strays that are not on the symbol roster (probe/test
        # rows) render only with "show strategies with 0 trades" on.
        for strategy, data in stats.items():
            if strategy in roster:
                continue
            total = data.get("total") or {}
            sessions = data.get("sessions") or {}
            decay = data.get("decay") or {}
            for mode, metrics in sorted(sessions.items()):
                rows.append((
                    strategy,
                    str(mode).upper(),
                    metrics,
                    decay.get("verdict", ""),
                ))
            if not sessions and total:
                rows.append((strategy, "-", total, decay.get("verdict", "")))

        if not self.show_zero.isChecked():
            rows = [
                row for row in rows if int(row[2].get("trades", 0) or 0) > 0
            ]

        cells = []
        for (strategy, mode, m, trend) in rows:
            values = [
                strategy,
                mode,
                str(int(m.get("trades", 0))),
                f"{float(m.get('win_rate', 0.0)):.1f}%",
                f"${float(m.get('net_pnl', 0.0)):,.2f}",
                f"${float(m.get('expectancy', 0.0)):,.2f}",
                f"${float(m.get('max_drawdown', 0.0)):,.2f}",
                trend or "--",
            ]
            pnl = float(m.get("net_pnl", 0.0))
            token = "win" if pnl > 0 else "loss" if pnl < 0 else "neutral"
            money = ui_theme.theme().color(token)
            colors = {4: money, 5: money, 6: money}
            # Fade alerts: FADING red, WATCH amber (loss color for both
            # reads harder on a dark table), IMPROVED green; everything
            # else stays neutral.
            if trend == "IMPROVED":
                colors[7] = ui_theme.theme().color("win")
            elif trend in ("FADING", "WATCH"):
                colors[7] = ui_theme.theme().color("loss")
            else:
                colors[7] = ui_theme.theme().color("text_dim")
            # Hovering a row reveals the untruncated name, so a long
            # strategy label is never information you simply cannot get.
            tip = strategy if len(strategy) > 18 else ""
            cells.append((values, colors, tip))
        return cells
