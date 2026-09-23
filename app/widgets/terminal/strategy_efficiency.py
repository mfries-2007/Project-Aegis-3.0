from PySide6.QtGui import QColor
from PySide6.QtCore import Qt
from ui import theme as ui_theme
from PySide6.QtWidgets import (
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
    engine's closed-trade store via PaperTradingEngine.strategy_efficiency().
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

        self.table = QTableWidget()

        self.table.setColumnCount(8)

        self.table.setHorizontalHeaderLabels([
            "Strategy",
            "Mode",
            "Trades",
            "Win Rate",
            "PnL",
            "Expectancy",
            "Max DD",
            "Trend",
        ])

        self.table.horizontalHeader().setSectionResizeMode(
            QHeaderView.Stretch
        )

        self.table.verticalHeader().setVisible(False)

        self.table.setAlternatingRowColors(True)

        self.table.setEditTriggers(
            QTableWidget.NoEditTriggers
        )

        layout.addWidget(self.table)

    def update_report(self, report):

        rows = []

        for strategy, data in (report or {}).items():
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

        self.table.setRowCount(len(rows))

        for r, (strategy, mode, m, trend) in enumerate(rows):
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
            for c, text in enumerate(values):
                item = QTableWidgetItem(text)
                if c >= 4 and c < 7:
                    pnl = float(m.get("net_pnl", 0.0))
                    # theme().color() returns a hex string (used in QSS
                    # everywhere); Qt foreground needs a real QColor.
                    token = (
                        "win" if pnl > 0
                        else "loss" if pnl < 0
                        else "neutral"
                    )
                    item.setForeground(QColor(ui_theme.theme().color(token)))
                elif c == 7:
                    # Fade alerts: FADING red, WATCH amber (loss color
                    # for both reads harder on a dark table), IMPROVED
                    # green; everything else stays neutral.
                    item.setTextAlignment(Qt.AlignCenter)
                    if trend == "IMPROVED":
                        token = "win"
                    elif trend in ("FADING", "WATCH"):
                        token = "loss"
                    else:
                        token = "text_dim"
                    item.setForeground(QColor(ui_theme.theme().color(token)))
                self.table.setItem(r, c, item)
