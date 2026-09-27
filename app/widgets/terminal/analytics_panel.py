"""
Phase Analytics Panel — terminal view of the phase-report registry.

Shows the Phase 8 paper-validation report and the Phase 9 learning
evidence table (plus slots for every later phase), with a refresh
button. Reports render from the registry in
app/services/phase_analytics_service.py; new phases plug in there and
appear here automatically.
"""

from datetime import datetime

from PySide6.QtCore import Qt, QTimer

from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
)

from app.services.phase_analytics_service import phase_analytics_service
from ui import theme as ui_theme

# Auto-refresh cadence (ms): once a minute, off the widget's own timer
# — independent of the worker tick so the panel still refreshes when
# the market feed stalls.
ANALYTICS_REFRESH_MS = 60_000


class AnalyticsPanel(QWidget):
    """Phase analytics: one registry-driven report view + refresh."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Phase Analytics")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(6)

        # -------------------------------------------------
        # Header: phase selector + refresh
        # -------------------------------------------------

        header = QHBoxLayout()
        header.setSpacing(6)

        title = QLabel("PHASE ANALYTICS")
        title.setStyleSheet(
            "font-weight:bold; color:%s;"
            % ui_theme.theme().color("accent")
        )
        header.addWidget(title)

        self.phase_select = QComboBox()
        for meta in phase_analytics_service.metadata():
            label = (
                f"Phase {meta['phase']} - {meta['title']} "
                f"({meta['status']})"
            )
            self.phase_select.addItem(label, meta["phase"])
        self.phase_select.currentIndexChanged.connect(self.refresh)
        header.addWidget(self.phase_select, 1)

        self.refresh_button = QPushButton("REFRESH")
        self.refresh_button.clicked.connect(self.refresh)
        header.addWidget(self.refresh_button)

        layout.addLayout(header)

        self.status = QLabel("")
        self.status.setStyleSheet(
            "color:%s;" % ui_theme.theme().color("text_dim")
        )
        layout.addWidget(self.status)

        # -------------------------------------------------
        # Report body
        # -------------------------------------------------

        self.report_view = QTextBrowser()
        self.report_view.setOpenExternalLinks(False)
        # Layout contract: vertical growth only. Preformatted report
        # lines wrap instead of forcing a horizontal scrollbar.
        self.report_view.setLineWrapMode(QTextBrowser.WidgetWidth)
        layout.addWidget(self.report_view, 1)

        if self.phase_select.count():
            self.refresh()

        # Auto-refresh: the panel used to update only on click or when
        # the phase dropdown changed — the worker's 3 s tick never
        # reached it, so every number here read stale until the
        # operator happened to hit REFRESH (the "GUI never updates"
        # complaint, 2026-09-26). The report builders are cheap file
        # reads; ANALYTICS_REFRESH_MS paces the rebuild so the view
        # tracks its data without a per-tick re-render.
        self._auto_timer = QTimer(self)
        self._auto_timer.setInterval(ANALYTICS_REFRESH_MS)
        self._auto_timer.timeout.connect(self._auto_tick)
        self._auto_timer.start()

    def _auto_tick(self):
        """Auto-refresh only while the terminal is visible.

        The report builders are file reads (never subprocess spawns —
        console exes allocate a visible cmd.exe window from a windowed
        app, the 2026-09-27 flood). Hidden windows still get Qt timers,
        so the visibility check also stops pointless rebuilds while
        minimized or closed-to-tray.
        """
        if not self.isVisible():
            return
        self.refresh()

    # -------------------------------------------------
    # Rendering
    # -------------------------------------------------

    def refresh(self):
        phase = self.phase_select.currentData()
        if phase is None:
            return
        report = phase_analytics_service.report(int(phase))
        self.report_view.setHtml(self._render(phase, report))

    def _render(self, phase, report) -> str:
        if report.get("planned"):
            return (
                f"<h3>Phase {phase}</h3>"
                f"<p>{report.get('note', 'Planned.')}</p>"
            )
        if report.get("error"):
            self.status.setText(f"report error: {report['error']}")
            return (
                f"<h3>Phase {phase}</h3>"
                "<p style='color:%s;'>Report build failed: "
                % ui_theme.theme().color("loss")
                + f"{report['error']}</p>"
            )
        self.status.setText(
            f"updated {datetime.now().strftime('%H:%M:%S')}"
        )
        if phase == 8:
            body = self._render_phase8(report)
        elif phase == 9:
            body = self._render_phase9(report)
        elif phase == 10:
            body = self._render_phase10(report)
        elif phase == 13:
            body = self._render_phase13(report)
        elif phase == 15:
            body = self._render_phase15(report)
        elif report.get("text") is not None:
            body = f"<pre>{self._escape(report['text'])}</pre>"
        else:
            body = f"<pre>{self._escape(report)}</pre>"
        return f"<h3>Phase {phase}</h3>{body}"

    def _render_phase8(self, report) -> str:
        rows = []
        overall = report.get("overall") or {}
        rows.append(
            self._kv_row("Overall win rate", f"{overall.get('win_rate', 0)}%")
        )
        rows.append(self._kv_row("Expectancy", overall.get("expectancy", 0)))
        rows.append(
            self._kv_row(
                "Exit criteria met",
                "YES" if report.get("exit_criteria_met") else "NO",
            )
        )
        for name, item in (report.get("checklist") or {}).items():
            passed = bool(item.get("passed"))
            color = ui_theme.theme().color("win") if passed else ui_theme.theme().color("loss")
            rows.append(
                f"<tr><td>{self._escape(name)}</td>"
                f"<td style='color:{color};font-weight:bold;'>"
                f"{'PASS' if passed else 'NOT MET'}</td>"
                f"<td>{self._escape(item.get('detail', ''))}</td></tr>"
            )
        for source, metrics in (
            report.get("sources") or {}
        ).items():
            rows.append(
                f"<tr><td>source {self._escape(source)}</td>"
                f"<td colspan='2'>{metrics.get('trades', 0)} trades, "
                f"win rate {metrics.get('win_rate', 0)}%, "
                f"expectancy {metrics.get('expectancy', 0)}</td></tr>"
            )
        return (
            "<table width='100%' cellpadding='3'>"
            + "".join(rows) + "</table>"
        )

    def _render_phase9(self, report) -> str:
        summary = report.get("summary", {})
        rows = [
            self._kv_row("Records", summary.get("records", 0)),
            self._kv_row("Groups", summary.get("groups", 0)),
            self._kv_row("Reliable groups", summary.get("reliable_groups", 0)),
            self._kv_row("Validated groups", summary.get("validated_groups", 0)),
        ]
        oos = report.get("out_of_sample", {}).get("model_oos", {})
        if oos.get("sufficient"):
            rows.append(
                self._kv_row(
                    "Model OOS accuracy",
                    summary.get("model_oos_accuracy", "--"),
                )
            )
        else:
            rows.append(
                f"<tr><td colspan='2' style='color:%s;" % ui_theme.theme().color("text_dim") + "'>"
                f"{oos.get('note', 'model OOS: insufficient data')}"
                f"</td></tr>"
            )
        for name, group in (report.get("groups") or {}).items():
            flags = []
            if group.get("reliable"):
                flags.append("reliable")
            if group.get("validated"):
                flags.append("VALIDATED")
            # Strategy group names "Pullback|TRENDING_BULL" tint with
            # the strategy's fixed pastel accent.
            accent = ui_theme.theme().strategy_accent(
                str(name).split("|")[0]
            )
            rows.append(
                f"<tr><td style='color:{accent};font-weight:bold;'>"
                f"{self._escape(name)}</td>"
                f"<td>{group.get('trades', 0)} trades, "
                f"win rate {group.get('win_rate', 0)}%, "
                f"expectancy {group.get('expectancy', 0)}"
                + (f" [{', '.join(flags)}]" if flags else "")
                + "</td></tr>"
            )
        return (
            "<table width='100%' cellpadding='3'>"
            + "".join(rows) + "</table>"
        )

    def _render_phase10(self, report) -> str:
        gates = report.get("gates", {})
        oos = report.get("out_of_sample", {})
        summary = report.get("summary", {})

        oos_color = ui_theme.theme().color("win") if oos.get("passed") else ui_theme.theme().color("loss")
        rows = [
            f"<tr><td colspan='2' style='color:{oos_color};font-weight:bold;'>"
            f"{'OOS GATE PASSED' if oos.get('passed') else 'OOS GATE NOT PASSED'}"
            f"</td></tr>",
            f"<tr><td colspan='2' style='color:%s;" % ui_theme.theme().color("text_dim") + "'>"
            f"{self._escape(oos.get('note', ''))}</td></tr>",
            self._kv_row(
                "Records",
                summary.get("records", 0),
            ),
            self._kv_row(
                "Trusted groups",
                (
                    f"{summary.get('trusted_groups', 0)} / "
                    f"{summary.get('groups', 0)}"
                ),
            ),
        ]
        for name, group in (report.get("groups") or {}).items():
            verdict_color = (
                ui_theme.theme().color("win") if group.get("trusted") else ui_theme.theme().color("text_dim")
            )
            sample = group.get("gates", {}).get("minimum_sample", {})
            rows.append(
                f"<tr><td>{self._escape(name)}</td>"
                f"<td>{group.get('trades', 0)} trades, win rate "
                f"{group.get('win_rate', 0)}%, 95% lower bound "
                f"{group.get('win_rate_lower_95', 0)}% "
                f"<span style='color:{verdict_color};'>"
                f"{'TRUSTED' if group.get('trusted') else 'not trusted'}"
                f"</span>"
                + (
                    f" <span style='color:%s;" % ui_theme.theme().color("text_dim") + "'>"
                    f"({sample.get('have', 0)}/{sample.get('required', 0)} "
                    f"sample)</span>"
                    if not sample.get("passed")
                    else ""
                )
                + "</td></tr>"
            )
        return (
            "<table width='100%' cellpadding='3'>"
            + "".join(rows) + "</table>"
        )

    def _render_phase15(self, report) -> str:
        """Real-money readiness scorecard: gate table + ETA verdict.

        The scorecard's print_scorecard() returns its snapshot dict;
        this renders the gates with pass/fail color and the ETA line
        as the verdict. Recomputed on every refresh.
        """
        rows = []

        def _gate_row(name, observed, gate_text, passed):
            color = (
                ui_theme.theme().color("win")
                if passed
                else ui_theme.theme().color("loss")
            )
            rows.append(
                f"<tr><td>{self._escape(name)}</td>"
                f"<td>{self._escape(observed)}</td>"
                f"<td>{self._escape(gate_text)}</td>"
                f"<td style='color:{color};font-weight:bold;'>"
                f"{'MET' if passed else 'OPEN'}</td></tr>"
            )

        rows_total = report.get("rows") or 0
        _gate_row(
            "Learning rows", rows_total, "200+ for the trainer gate",
            rows_total >= 200,
        )

        rate = report.get("rate")
        _gate_row(
            "Accrual rate",
            f"{rate:.1f}/week" if rate is not None else "unknown",
            "50+/week with uptime + 4 symbols",
            bool(rate is not None and rate >= 50.0),
        )

        cells = report.get("cells") or {}
        at_bar = cells.get("at_bar") or 0
        groups = cells.get("groups") or 0
        _gate_row(
            "Evidence cells at bar",
            f"{at_bar}/{groups}",
            f"n>={cells.get('min_trades', 50)} per cell",
            at_bar > 0,
        )

        model = report.get("model") or {}
        auc = model.get("oos_auc")
        _gate_row(
            "Trainer ship gate",
            (
                f"AUC {auc:.3f}, rows {model.get('eligible_rows')}"
                if isinstance(auc, (int, float))
                else str(model.get("ship"))
            ),
            "OOS AUC > 0.55 + null-beating",
            bool(model.get("ship")),
        )

        uptime = report.get("uptime") or {}
        uptime_days = uptime.get("days") or 0
        _gate_row(
            "App uptime",
            f"{uptime_days} active day(s)",
            "daily 08:00-22:00 (keepalive)",
            uptime_days >= 5,
        )

        rounds = report.get("rounds") or {}
        age = rounds.get("age_days")
        _gate_row(
            "Round freshness",
            (
                f"{rounds.get('file')} ({age}d)"
                if age is not None
                else "none"
            ),
            "nightly round + re-verdict",
            age is not None and age <= 1.5,
        )

        eta_weeks = report.get("eta_weeks")
        if rows_total >= 200:
            eta_html = (
                "ROW GATE MET — binding constraint is now the paper "
                "phase (30 trades/setup at 80% OOS WR)"
            )
            eta_color = ui_theme.theme().color("win")
        elif eta_weeks is not None:
            eta_html = (
                f"~{eta_weeks:.0f} weeks to 200 rows at the measured "
                "rate (levers: uptime, symbol coverage)"
            )
            eta_color = ui_theme.theme().color("text")
        else:
            eta_html = "cannot compute: no measured accrual rate"
            eta_color = ui_theme.theme().color("loss")

        return (
            "<table width='100%' cellpadding='3'>"
            "<tr><td><b>Gate</b></td><td><b>Now</b></td>"
            "<td><b>Requirement</b></td><td><b>Status</b></td></tr>"
            + "".join(rows)
            + "</table>"
            f"<p style='color:{eta_color};font-weight:bold;'>"
            f"ETA TO MICRO-LIVE: {eta_html}</p>"
        )

    def _render_phase13(self, report) -> str:
        """Nightly strategy memory: verdicts, trends, paused list."""

        verdict_colors = {
            "keep": ui_theme.theme().color("win"),
            "pause": ui_theme.theme().color("loss"),
            "accumulate": ui_theme.theme().color("warn"),
        }
        rows = [
            self._kv_row(
                "Trades",
                (
                    f"{report.get('trades', 0)} total, "
                    f"expectancy {report.get('expectancy', 0)}"
                ),
            ),
            self._kv_row(
                "Snapshots stored",
                f"{report.get('snapshot_count', 0)}"
                + (
                    f" (since {report.get('first_snapshot_at', '?')})"
                    if report.get("first_snapshot_at")
                    else ""
                ),
            ),
        ]

        paused = report.get("paused") or []
        if paused:
            rows.append(
                "<tr><td><b>PAUSED (live gate)</b></td>"
                "<td style='color:%s;font-weight:bold;'>%s</td></tr>"
                % (
                    ui_theme.theme().color("loss"),
                    self._escape(", ".join(paused)),
                )
            )
        else:
            rows.append(
                "<tr><td><b>PAUSED (live gate)</b></td>"
                "<td style='color:%s;'>none</td></tr>"
                % ui_theme.theme().color("text_dim")
            )

        changes = report.get("changes") or {}
        for name, verdict in (report.get("strategies") or {}).items():
            color = verdict_colors.get(
                verdict["verdict"], ui_theme.theme().color("text_dim")
            )
            # Per-strategy accent: the same pastel everywhere a
            # strategy name appears, so trends read by color.
            accent = ui_theme.theme().strategy_accent(name)
            delta = ""
            change = changes.get(name)
            if change:
                delta = (
                    " <span style='color:%s;'>(+%s trades, "
                    "expect %+.4f)</span>"
                    % (
                        ui_theme.theme().color("text_dim"),
                        change["new_trades"],
                        change["expectancy_delta"],
                    )
                )
            rows.append(
                "<tr><td style='color:%s;font-weight:bold;'>%s</td>"
                "<td>%s trades, "
                "win rate %s, "
                "expectancy %s, "
                "%s regime(s) "
                "<span style='color:%s;font-weight:bold;'>%s</span>"
                "%s</td></tr>"
                % (
                    accent,
                    self._escape(name),
                    verdict.get("trades", 0),
                    verdict.get("win_rate", 0),
                    verdict.get("expectancy", 0),
                    verdict.get("regimes", 0),
                    color,
                    self._escape(verdict["verdict"].upper()),
                    delta,
                )
            )

        body = (
            "<table width='100%' cellpadding='3'>"
            + "".join(rows) + "</table>"
        )

        verdict_changes = report.get("verdict_changes") or []
        if verdict_changes:
            body += "<p><b>Verdict changes since last night:</b><br>"
            body += self._escape("; ".join(verdict_changes)) + "</p>"
        return body

    @staticmethod
    def _kv_row(key, value) -> str:
        return f"<tr><td><b>{key}</b></td><td>{value}</td></tr>"

    @staticmethod
    def _escape(value) -> str:
        text = str(value)
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
