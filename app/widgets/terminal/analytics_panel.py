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
        elif phase == 16:
            body = self._render_phase16(report)
        elif phase == 17:
            body = self._render_phase17(report)
        elif report.get("text") is not None:
            body = f"<pre>{self._escape(report['text'])}</pre>"
        else:
            body = f"<pre>{self._escape(report)}</pre>"
        return f"<h3>Phase {phase}</h3>{body}"

    def _progress_mark(self, progress):
        """The 0-100 mark for the Phase 8 exit criteria.

        A plain bar plus the raw percentage. The bar is drawn from the
        report's own components, so it fills in step with the real
        gates - including the two continuous ones (sample count and win
        rate), which is the whole reason this is not a "3 of 6 passed"
        counter that sits frozen for weeks.
        """
        percent = float(progress.get("percent") or 0.0)
        closed = progress.get("closed_trades")
        minimum = progress.get("minimum_sample")
        bar_width = 320
        filled = int(round(bar_width * min(max(percent, 0.0), 100.0) / 100.0))
        token = (
            "win" if percent >= 100 else "warn" if percent >= 50 else "loss"
        )
        color = ui_theme.theme().color(token)
        track = ui_theme.theme().color("border")
        detail = ""
        if closed is not None and minimum:
            detail = (
                f" &nbsp;&nbsp;({closed}/{minimum} trades, "
                f"win rate {progress.get('win_rate', 0)}% of "
                f"{progress.get('target_win_rate', 0)}% target)"
            )
        return (
            "<table width='100%' cellpadding='4'><tr>"
            f"<td style='color:{color};font-size:20px;font-weight:bold;"
            f"width:70px;'>{percent:.1f}%</td>"
            f"<td><div style='background:{track};height:14px;"
            f"border-radius:7px;width:{bar_width}px;'>"
            f"<div style='background:{color};height:14px;"
            f"border-radius:7px;width:{filled}px;'></div></div>{detail}</td>"
            "</tr></table>"
        )

    def showEvent(self, event):
        """Refresh when the panel becomes visible.

        The 60s auto-timer deliberately skips rebuilds while hidden
        (`_auto_tick` returns early when `isVisible()` is False), so a
        panel living in a non-selected tab kept showing whatever it
        last rendered - the "validation report doesn't update" report.
        Rebuilding here means the numbers are correct the moment the
        operator looks at them, without un-throttling the hidden timer.
        """
        super().showEvent(event)
        self.refresh()

    def _render_phase8(self, report) -> str:
        rows = []
        overall = report.get("overall") or {}
        rows.append(self._progress_mark(report.get("progress") or {}))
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

    def _render_phase16(self, report) -> str:
        """Realised vs modelled fee drift, and the tier in force.

        The headline is the DRIFT, not the discount: a discount number
        with no sample behind it is exactly the kind of figure this
        project has been wrong about before. So the sample size and its
        sufficiency are printed first, and an unearned measurement says
        so instead of showing 0.00%.

        Colour is tied to the SIGN of the drift, which is the thing
        worth noticing at a glance: realised ABOVE modelled means the
        exchange is charging more than the model assumes, and every
        profitability figure in the corpus is optimistic by that much.
        """
        theme = ui_theme.theme()
        tier = report.get("tier") or {}
        taker = tier.get("taker") or {}
        maker = tier.get("maker") or {}
        rows = []

        def _pct(value):
            return f"{value * 100:.4f}%" if isinstance(value, (int, float)) else "--"

        def _b(value):
            return f"{value:.2f}" if isinstance(value, (int, float)) else "--"

        source = str(report.get("configured_source") or "list")
        source_color = theme.color(
            "win" if source == "measured" else "text_dim"
        )
        rows.append(self._kv_row(
            "Configured tier source",
            f"<span style='color:{source_color};font-weight:bold;'>"
            f"{source.upper()}</span>",
        ))
        rows.append(self._kv_row(
            "Configured discount",
            _pct(report.get("configured_discount")),
        ))
        rows.append(self._kv_row(
            "Configured taker rate",
            _pct(report.get("configured_rate")),
        ))

        # FX is a PREREQUISITE, not a footnote. Delta settles in INR
        # while prices quote USD, so with AEGIS_INR_PER_USD unset NO
        # fill can produce a rate -- and the sample is then empty for a
        # reason that has nothing to do with fills. Saying so here stops
        # the operator hunting for fills that were never missing.
        fx_env = str(report.get("fx_env") or "AEGIS_INR_PER_USD")
        fx_rate = report.get("fx_rate")
        rows.append(self._kv_row(
            "INR/USD conversion",
            (
                f"<span style='color:{theme.color('win')};'>{fx_rate:g}</span>"
                f" <span style='color:{theme.color('text_dim')};font-size:90%;'>({fx_env})</span>"
                if isinstance(fx_rate, (int, float))
                else (
                    f"<span style='color:{theme.color('warn')};'>NOT SET</span>"
                    f" <span style='color:{theme.color('text_dim')};font-size:90%;"
                    f"'>cannot measure tier -- set {fx_env}</span>"
                )
            ),
        ))

        legs = tier.get("legs") or 0
        fills = tier.get("fills") or 0
        rows.append(self._kv_row(
            "Measured legs / fills",
            f"{legs} / {fills} (need {tier.get('minimum_legs')} / "
            f"{tier.get('minimum_fills')})",
        ))

        if not taker.get("sufficient"):
            rows.append(
                "<tr><td colspan='2' style='color:%s;'>"
                % theme.color("warn")
                + "TIER NOT EARNED YET: "
                + self._escape(str(taker.get("reason") or "no fills"))
                + ". Reporting list price until it is.</td></tr>"
            )
        else:
            drift = taker.get("drift_bps")
            color = theme.color(
                "loss" if (drift or 0) > 0 else "win"
            )
            discount = taker.get("implied_discount") or 0.0
            rows.append(self._kv_row(
                "Measured taker discount",
                f"<span style='color:{theme.color('win') if discount > 0 else theme.color('text')};"
                f"font-weight:bold;'>{_pct(discount)}</span>",
            ))
            rows.append(self._kv_row(
                "Realised taker rate",
                f"<span style='color:{color};'>{_pct(taker.get('realised_rate'))}"
                f" ({_b(drift)} bps vs modelled)</span>",
            ))
            rows.append(self._kv_row(
                "Maker discount",
                _pct(maker.get("implied_discount"))
                + (
                    ""
                    if maker.get("sufficient")
                    else " (not earned: %s)"
                    % self._escape(str(maker.get("reason") or ""))
                ),
            ))

        share = report.get("maker") or {}
        rows.append(self._kv_row(
            "Maker share of filled notional",
            _pct(share.get("share"))
            + (
                ""
                if share.get("sufficient")
                else " (not measured: %s)"
                % self._escape(str(share.get("reason") or ""))
            ),
        ))

        # The threshold that decides whether a fee tier is even worth
        # chasing for the reversion ports.
        threshold = report.get("reversion_ports_threshold")
        if isinstance(threshold, (int, float)):
            discount = taker.get("implied_discount")
            if isinstance(discount, (int, float)):
                verdict = (
                    "reached"
                    if discount >= threshold
                    else f"{_pct(threshold - discount)} short of"
                )
                rows.append(self._kv_row(
                    "Reversion ports unlock",
                    f"needs {_pct(threshold)} off list taker -- {verdict}",
                ))
            else:
                rows.append(self._kv_row(
                    "Reversion ports unlock",
                    f"needs {_pct(threshold)} off list taker -- unmeasured",
                ))

        reasons = tier.get("reasons") or {}
        if reasons:
            rows.append(
                "<tr><td colspan='2' style='color:%s;font-size:90%%;'>"
                % theme.color("text_dim")
                + "legs not measured: "
                + self._escape(
                    ", ".join(f"{k} x{v}" for k, v in sorted(reasons.items()))
                )
                + "</td></tr>"
            )

        body = (
            "<table width='100%' cellpadding='3'>"
            + "".join(rows)
            + "</table>"
        )

        drift_rows = report.get("drift") or []
        if drift_rows:
            body += (
                "<p><b>Recent fills — realised vs modelled (bps)</b></p>"
                "<table width='100%' cellpadding='2'>"
                "<tr><td><b>time</b></td><td><b>symbol</b></td>"
                "<td><b>leg</b></td><td><b>role</b></td>"
                "<td><b>realised</b></td><td><b>modelled</b></td>"
                "<td><b>drift</b></td></tr>"
            )
            for row in drift_rows[-15:]:
                drift = row.get("drift_bps")
                color = theme.color(
                    "loss" if (drift or 0) > 0 else "win"
                )
                body += (
                    "<tr><td>{time}</td><td>{symbol}</td><td>{leg}</td>"
                    "<td>{role}</td><td>{realised}</td><td>{modelled}</td>"
                    "<td style='color:{color};font-weight:bold;'>{drift}</td>"
                    "</tr>".format(
                        time=self._escape(str(row.get("time") or "?")),
                        symbol=self._escape(str(row.get("symbol") or "?")),
                        leg=self._escape(str(row.get("leg") or "?")),
                        role=self._escape(str(row.get("role") or "?")),
                        realised=_b(row.get("realised_bps")),
                        modelled=_b(row.get("modelled_bps")),
                        drift=_b(drift),
                        color=color,
                    )
                )
            body += "</table>"
        else:
            body += (
                "<p style='color:%s;'>No measured fills yet. The realised "
                "tier is unknown, which is different from zero: it is "
                "listed at Delta's published rate until enough fills "
                "carry a commission.</p>" % theme.color("text_dim")
            )
        body += self._render_advisory_state(theme)
        return body

    def _render_advisory_state(self, theme) -> str:
        """The ML layer, next to the fee tier it also distorts.

        Same reasoning as the fee drift above, applied to the model: an
        unmeasured or untrusted component is not a neutral one. A
        multiplier sitting at 1.0 forever LOOKS like "the model is
        leaving my decisions alone", when the honest reading is "the
        model has never had anything to say". Those need different
        fixes, and only one of them is a wait.

        Reads only `learning/` and `data/`, never `execution/` --
        tests/test_execution_safety.py forbids app/ from importing the
        execution layer, and the fee tier already pays that price by
        receiving its data through phase_analytics_service.
        """
        try:
            from learning.advisor_state import advisory_state
        except Exception:  # noqa: BLE001 - a panel must never crash
            return ""
        try:
            state = advisory_state()
        except Exception:  # noqa: BLE001 - unreadable data is not a crash
            return (
                "<p style='color:%s;'>ML layer state unavailable.</p>"
                % theme.color("warn")
            )
        if not state.get("available"):
            return (
                "<p style='color:%s;'>No advisory journal yet.</p>"
                % theme.color("text_dim")
            )

        rows = []
        total = state.get("advisories") or 0
        histogram = state.get("verdicts") or {}
        top = sorted(histogram.items(), key=lambda kv: -kv[1])[:4]
        summary = ", ".join(f"{name} {count}" for name, count in top) or "--"

        # The headline. If the multiplier has never moved, the model
        # cannot have influenced a single decision, and reporting the
        # multiplier as if it were a tuned parameter would be a lie.
        if state.get("never_advised"):
            token = "warn"
            gate = (
                "<span style='color:%s;font-weight:bold;'>NEVER ADVISED"
                "</span> &mdash; multiplier 1.0 and untrusted on all "
                "%s rows; nothing the ML layer did could have changed a "
                "trade" % (theme.color("warn"), total)
            )
        else:
            token = "win" if state.get("trusted_rate") else "text_dim"
            gate = "%s%% trusted" % (
                round((state.get("trusted_rate") or 0) * 100, 2)
            )

        rows.append(self._kv_row("Advisories recorded", total))
        rows.append(self._kv_row("Verdicts", self._escape(summary)))
        rows.append(self._kv_row("Model gate", gate))
        rows.append(self._kv_row(
            "Moved a multiplier",
            f"{state.get('rows_moved') or 0} of {total}",
        ))
        rows.append(self._kv_row(
            "Carried a probability",
            state.get("rows_with_probability") or 0,
        ))
        rows.append(self._kv_row(
            "Scored against trades",
            (
                f"{state.get('scored_buckets')} scorable bucket(s), "
                f"verdict {state.get('verdict')}"
            ),
        ))

        drift = state.get("drift") or {}
        if not drift.get("available"):
            # Unmeasured is not stable, and it is not drift either.
            drift_text = (
                "<span style='color:%s;'>NOT MEASURED</span> "
                "&mdash; no drift verdict has been evaluated; this is not "
                "the same as a clean result"
                % theme.color("warn")
            )
        else:
            names = drift.get("drifted_features") or []
            drift_text = (
                "<span style='color:%s;font-weight:bold;'>%s</span>"
                % (
                    theme.color("loss" if drift.get("drifted") else "win"),
                    "DRIFTED" if drift.get("drifted") else "STABLE",
                )
                + (
                    " &mdash; " + self._escape(", ".join(names[:4]))
                    + (f" (+{len(names) - 4} more)" if len(names) > 4 else "")
                    if names
                    else ""
                )
            )
            if drift.get("confidence_multiplier") is not None:
                drift_text += (
                    f" &middot; confidence multiplier "
                    f"{drift.get('confidence_multiplier')}"
                )
            if drift.get("eligible_rows") is not None:
                drift_text += (
                    f" on {drift.get('eligible_rows')} rows"
                )
        rows.append(self._kv_row("Model drift", drift_text))

        body = (
            "<p><b>ML advisor &mdash; live state</b></p>"
            "<table width='100%' cellpadding='3'>"
            + "".join(rows) + "</table>"
        )
        if state.get("never_advised"):
            body += (
                "<p style='color:%s;font-size:90%%;'>The advisor is being "
                "consulted and is declining to answer, every time. That is "
                "a sample-size or threshold problem in "
                "<code>learning/advisor.py</code>, not a passing result: "
                "an unconsulted model and a consulted-and-silent one "
                "differ only in the log.</p>" % theme.color(token)
            )
        return body

    def _render_phase17(self, report) -> str:
        """Sandbox autopilot: loop liveness, today's funnel, safety envelope.

        The state token drives the color — RUNNING green, STALE amber,
        OFFLINE red — so a dead loop is visible at a glance instead of
        hiding behind a stale table.
        """
        state = str(report.get("state") or "OFFLINE")
        token = (
            "win" if state == "RUNNING"
            else "warn" if state == "STALE"
            else "loss"
        )
        rows = [
            "<tr><td colspan='2' style='color:%s;font-weight:bold;'>"
            "LOOP %s</td></tr>"
            % (ui_theme.theme().color(token), self._escape(state))
        ]
        age = report.get("age_seconds")
        if age is not None:
            rows.append(self._kv_row("Last cycle", f"{float(age):.0f}s ago"))
        rows.append(
            self._kv_row(
                "Modes today",
                ", ".join(report.get("modes_today") or []) or "--",
            )
        )
        rows.append(
            self._kv_row(
                "Roster",
                ", ".join(report.get("roster") or []) or "--",
            )
        )

        rows.append(
            "<tr><td colspan='2' style='color:%s;font-weight:bold;'>"
            "TODAY</td></tr>" % ui_theme.theme().color("accent")
        )
        rows.append(self._kv_row("Cycles", report.get("cycles_today", 0)))
        rows.append(
            self._kv_row("Scans (symbol x mode)", report.get("scans_today", 0))
        )
        rows.append(
            self._kv_row(
                "execution_ready candidates", report.get("ready_today", 0)
            )
        )
        rows.append(
            self._kv_row(
                "Skipped / errors",
                f"{report.get('skipped_today', 0)} / "
                f"{report.get('errors_today', 0)}",
            )
        )
        entries = int(report.get("entries_today") or 0)
        rows.append(
            "<tr><td>Entries opened</td>"
            "<td style='color:%s;font-weight:bold;'>%d</td></tr>"
            % (
                ui_theme.theme().color("win")
                if entries
                else ui_theme.theme().color("text_dim"),
                entries,
            )
        )

        rows.append(
            "<tr><td colspan='2' style='color:%s;font-weight:bold;'>"
            "SAFETY ENVELOPE</td></tr>" % ui_theme.theme().color("accent")
        )
        live = report.get("live_allowed")
        rows.append(
            "<tr><td>LIVE_ALLOWED</td><td style='color:%s;'>%s</td></tr>"
            % (
                ui_theme.theme().color("loss")
                if live
                else ui_theme.theme().color("win"),
                self._escape(
                    f"{live} (False = live hard-blocked in code)"
                ),
            )
        )
        rows.append(
            self._kv_row(
                "Execution env",
                report.get("execution_env") or "non-live (sandbox default)",
            )
        )
        kill = report.get("kill_switch")
        rows.append(
            "<tr><td>Kill switch</td><td style='color:%s;'>%s</td></tr>"
            % (
                ui_theme.theme().color("loss")
                if kill
                else ui_theme.theme().color("win"),
                "PRESENT -- every order blocked"
                if kill
                else "absent",
            )
        )
        if report.get("last_event"):
            rows.append(
                self._kv_row(
                    "Last audit event",
                    f"{report['last_event']} at "
                    f"{report.get('last_event_at', '?')}",
                )
            )
        return (
            "<table width='100%' cellpadding='3'>"
            + "".join(rows) + "</table>"
        )

    @staticmethod
    def _escape(value) -> str:
        text = str(value)
        return (
            text.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
