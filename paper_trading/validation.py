"""
Phase 8 paper-trading validation reporting.

Consolidates the paper-trading dataset into a single, honest evidence
report:

- per-source metrics for PAPER_MANUAL vs PAPER_SYSTEM (never mixed),
- risk-gate measures (consecutive losses, worst-day PnL),
- the explicit Phase 8 exit-criteria checklist,
- optional persistence to `data/paper_trading/validation_report.json`.

Read-only by contract: nothing here changes thresholds or decisions.
"""

import json
from pathlib import Path

from config.win_rate_policy import PAPER_VALIDATION_WIN_RATE
from core.paths import DATA_DIR

from paper_trading.metrics import calculate_metrics

REPORT_PATH = DATA_DIR / "paper_trading" / "validation_report.json"

SOURCE_KEYS = {
    "PAPER_MANUAL": "manual",
    "PAPER_SYSTEM": "system",
}

MINIMUM_SAMPLE = 30
# The paper-trading REPORTING target, not the live gate: see
# config/win_rate_policy.py for why it sits below the gate on purpose.
TARGET_WIN_RATE = PAPER_VALIDATION_WIN_RATE
MAX_CONSECUTIVE_LOSSES = 5
MAX_DAILY_LOSS = None  # optional daily risk limit (absolute currency loss)


def _closed(trades):
    return [t for t in trades if str(t.get("status", "")).upper() == "CLOSED"]


def _trade_time(trade):
    return trade.get("closed_at") or trade.get("opened_at") or ""


def _by_closed_at(trades):
    return sorted(trades, key=_trade_time)


def _consecutive_losses(trades):
    """Longest streak of back-to-back losing trades (chronological)."""
    streak = worst = 0
    for trade in _by_closed_at(trades):
        if (trade.get("realized_pnl") or 0) < 0:
            streak += 1
            worst = max(worst, streak)
        else:
            streak = 0
    return worst


def _worst_day(trades):
    """Most negative calendar-day PnL total (UTC date of close)."""
    daily = {}
    for trade in trades:
        closed_at = trade.get("closed_at") or ""
        day = str(closed_at)[:10]
        daily[day] = daily.get(day, 0.0) + (trade.get("realized_pnl") or 0.0)
    return min(daily.values()) if daily else 0.0


def _source_bucket(metadata_source):
    source = str(metadata_source or "").upper()
    return SOURCE_KEYS.get(source, "unspecified")


def _group_by_source(trades, contexts):
    """Map each closed trade to its decision-context source."""
    source_by_trade = {}
    for context in contexts:
        trade_id = context.get("trade_id")
        if trade_id and "decision" in context:
            source_by_trade[trade_id] = context.get("source")

    buckets = {"manual": [], "system": [], "unspecified": []}
    for trade in _closed(trades):
        source = source_by_trade.get(trade.get("id")) or trade.get(
            "metadata", {}
        ).get("source")
        buckets[_source_bucket(source)].append(trade)
    return buckets


def _source_metrics(trades):
    metrics = calculate_metrics(trades, 0.0)
    return {
        "trades": metrics["trades"],
        "win_rate": round(metrics["win_rate"], 2),
        "expectancy": round(metrics["expectancy"], 8),
        "profit_factor": round(metrics["profit_factor"], 4),
        "net_pnl": round(metrics["net_pnl"], 8),
        "max_drawdown": round(metrics["max_drawdown"], 8),
        "consecutive_losses": _consecutive_losses(trades),
    }


def _risk_gates(trades):
    return {
        "max_consecutive_losses": MAX_CONSECUTIVE_LOSSES,
        "worst_consecutive_loss_streak": _consecutive_losses(trades),
        "consecutive_loss_gate_passed": (
            _consecutive_losses(trades) <= MAX_CONSECUTIVE_LOSSES
        ),
        "daily_loss_limit": MAX_DAILY_LOSS,
        "worst_day_pnl": round(_worst_day(trades), 8),
        "daily_loss_gate_passed": (
            True
            if MAX_DAILY_LOSS is None
            else _worst_day(trades) >= -MAX_DAILY_LOSS
        ),
    }


def build_validation_report(
    trades,
    contexts,
    minimum_sample=MINIMUM_SAMPLE,
    target_win_rate=TARGET_WIN_RATE,
):
    """
    Build the consolidated Phase 8 validation report from paper trades and
    decision contexts. Every section is derived from stored records only.
    """
    buckets = _group_by_source(trades, contexts)
    combined = _closed(trades)

    sources = {
        name: _source_metrics(records) for name, records in buckets.items()
    }

    # Phase 8 exit criteria, evaluated explicitly.
    unspecified = sources["unspecified"]
    sources_ready = unspecified["trades"] == 0
    enough = combined and len(combined) >= minimum_sample

    overall_metrics = _source_metrics(combined)
    meets_target = (
        enough
        and overall_metrics["win_rate"] >= target_win_rate
        and overall_metrics["expectancy"] > 0
    )
    risk_gates = _risk_gates(combined)
    gates_passed = (
        risk_gates["consecutive_loss_gate_passed"]
        and risk_gates["daily_loss_gate_passed"]
    )

    symbols = sorted(
        {t.get("symbol") for t in combined if t.get("symbol")}
    )
    checklist = {
        "both_symbols_represented": {
            "passed": {"BTCUSD", "ETHUSD"}.issubset(set(symbols)),
            "detail": symbols or "no closed trades",
        },
        "sources_separated": {
            "passed": sources_ready,
            "detail": (
                "every trade maps to PAPER_MANUAL or PAPER_SYSTEM"
                if sources_ready
                else f"{unspecified['trades']} trade(s) lack a context source"
            ),
        },
        "minimum_sample": {
            "passed": bool(enough),
            "detail": f"{len(combined)}/{minimum_sample} closed trades",
        },
        "target_win_rate": {
            "passed": bool(meets_target),
            "detail": (
                f"{overall_metrics['win_rate']}% vs target "
                f"{target_win_rate}% (expectancy "
                f"{overall_metrics['expectancy']})"
            ),
        },
        "risk_gates": {
            "passed": gates_passed,
            "detail": risk_gates,
        },
    }

    return {
        "phase": 8,
        "minimum_sample": minimum_sample,
        "target_win_rate": target_win_rate,
        "overall": {**overall_metrics, "meets_target": bool(meets_target)},
        "sources": sources,
        "risk_gates": risk_gates,
        "checklist": checklist,
        "exit_criteria_met": all(
            item["passed"] for item in checklist.values()
        ),
        "progress": _progress(
            checklist,
            len(combined),
            minimum_sample,
            overall_metrics.get("win_rate", 0.0),
            target_win_rate,
        ),
    }


def _progress(
    checklist,
    closed_trades,
    minimum_sample,
    win_rate,
    target_win_rate,
):
    """How far along the Phase 8 gates are, as a percentage to 100.

    Two of the six gates are CONTINUOUS - you can be 18/30 trades in,
    or at 61% of the target win rate - so a plain "3 of 6 passed" bar
    would sit frozen at 50% for weeks and tell the operator nothing.
    Those two contribute their real fraction; the rest are genuinely
    binary and contribute all-or-nothing.

    Every component is clamped to [0, 1] and the mean is taken over
    ALL six gates, so the number can only reach 100 when every gate is
    genuinely met. It is deliberately incapable of reaching 100 while
    a gate fails - a progress bar that fills regardless would be worse
    than none.
    """
    components = {}
    for name, item in (checklist or {}).items():
        components[name] = 1.0 if item.get("passed") else 0.0

    if minimum_sample > 0:
        components["minimum_sample_progress"] = min(
            1.0, max(0.0, float(closed_trades)) / float(minimum_sample)
        )
    if target_win_rate > 0:
        components["win_rate_progress"] = min(
            1.0, max(0.0, float(win_rate or 0.0)) / float(target_win_rate)
        )

    if not components:
        return {"percent": 0.0, "components": {}}

    percent = round(100.0 * sum(components.values()) / len(components), 1)
    return {
        "percent": percent,
        "components": {k: round(v, 4) for k, v in components.items()},
        "closed_trades": closed_trades,
        "minimum_sample": minimum_sample,
        "win_rate": win_rate,
        "target_win_rate": target_win_rate,
    }


def save_validation_report(report, destination=None):
    destination = Path(destination) if destination else REPORT_PATH
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(report, indent=2, sort_keys=True), encoding="utf-8"
    )
    return destination


def print_report(report, _print=None):
    emit = _print or print
    overall = report["overall"]
    emit(f"Phase {report['phase']} paper validation")
    emit(
        f"  closed trades : {overall['trades']} "
        f"(minimum {report['minimum_sample']})"
    )
    emit(f"  win rate      : {overall['win_rate']}%")
    emit(f"  expectancy    : {overall['expectancy']}")
    emit(f"  max drawdown  : {overall['max_drawdown']}")
    emit("  by source:")
    for name, metrics in report["sources"].items():
        emit(
            f"    {name:<11}: {metrics['trades']} trades, "
            f"win rate {metrics['win_rate']}%"
        )
    emit(
        "  risk gates    : "
        f"consecutive losses {report['risk_gates']['worst_consecutive_loss_streak']}"
        f"/{report['risk_gates']['max_consecutive_losses']}, "
        f"worst day {report['risk_gates']['worst_day_pnl']}"
    )
    emit("  exit criteria:")
    for name, item in report["checklist"].items():
        marker = "PASS" if item["passed"] else "FAIL"
        detail = item["detail"]
        if not isinstance(detail, str):
            detail = json.dumps(detail)
        emit(f"    [{marker}] {name}: {detail}")
    verdict = "MET" if report["exit_criteria_met"] else "NOT MET"
    emit(f"  Phase 8 exit criteria: {verdict}")


def main():
    from paper_trading.storage import PaperTradeStorage

    storage = PaperTradeStorage()
    report = build_validation_report(
        storage.load_latest(), storage.load_context()
    )
    print_report(report)
    path = save_validation_report(report)
    print(f"Report saved: {path}")
    return 0


if __name__ == "__main__":
    import sys

    sys.exit(main())
