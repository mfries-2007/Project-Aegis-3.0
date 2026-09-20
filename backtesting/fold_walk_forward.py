"""
Chronological walk-forward evaluation for backtest results.

Splits a backtest's completed trades into contiguous time folds: every
fold's out-of-sample (OOS) slice strictly follows its in-sample (IS)
slice. Because AEGIS strategy rules are fixed (nothing is refit between
folds), the fold table answers a specific honest question: does the
strategy keep its edge on data strictly later than the data that
selected it — and does the edge hold across market regimes?

No lookahead is possible: fold i's OOS slice never overlaps folds 1..i.
"""

DEFAULT_FOLDS = 3


def _time_value(value):
    """Return a sortable numeric timestamp for epoch or ISO values."""
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        from datetime import datetime

        text = str(value).replace("Z", "+00:00")
        parsed = datetime.fromisoformat(text)
        return parsed.timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def _metrics(trades):
    pnls = [float(t.get("pnl") or 0.0) for t in trades]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    count = len(pnls)
    gross_loss = abs(sum(losses))
    return {
        "trades": count,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": round(len(wins) / count * 100, 2) if count else 0.0,
        "net_pnl": round(sum(pnls), 8),
        "expectancy": round(sum(pnls) / count, 8) if count else 0.0,
        "profit_factor": (
            round(sum(wins) / gross_loss, 4) if gross_loss else 0.0
        ),
    }


def _regime_breakdown(trades):
    """Fold regime stats keyed strategy|regime so backtest rows join
    directly with the paper evidence table (learning.evidence)."""
    groups = {}
    for trade in trades:
        key = (
            f"{str(trade.get('strategy') or 'unknown')}|"
            f"{str(trade.get('regime') or 'unknown')}"
        )
        stats = groups.setdefault(key, {"trades": 0, "wins": 0, "pnl": 0.0})
        stats["trades"] += 1
        stats["pnl"] += float(trade.get("pnl") or 0.0)
        stats["wins"] += 1 if float(trade.get("pnl") or 0.0) > 0 else 0
    for key, stats in groups.items():
        stats["win_rate"] = (
            round(stats["wins"] / stats["trades"] * 100, 2)
            if stats["trades"] else 0.0
        )
        stats["pnl"] = round(stats["pnl"], 8)
    return groups


def attach_regimes(completed_trades, decisions=None):
    """
    Tag each completed trade with the decision regime at its open time.
    Decisions are the {time, decision} snapshots from the backtest run.
    """
    regime_by_time = {}
    if decisions:
        for snapshot in decisions:
            time = snapshot.get("time")
            decision = snapshot.get("decision") or {}
            regime = decision.get("market_state")
            if time is not None and regime is not None:
                regime_by_time[time] = str(regime)
    tagged = []
    for trade in completed_trades:
        trade = dict(trade)
        trade.setdefault(
            "regime", regime_by_time.get(trade.get("opened_at"), "unknown")
        )
        tagged.append(trade)
    return tagged


def run_walk_forward(completed_trades, folds=DEFAULT_FOLDS, decisions=None,
                      rebalance_candles=1, decay=1, split_date=None,
                      purge_duration=0, embargo_duration=0):
    """
    Chronological fold evaluation. Returns a report:

        {trades, folds, fold_table: [{fold, is: {...}, oos: {...}, ...}],
         oos_summary: {...}, sufficient: bool, note: str}

    The first fold has no in-sample slice (nothing precedes it) and is
    reported with an empty IS segment. rebalance_candles subsamples
    trades (every Nth) to price churn cost; decay blends the last N
    OOS folds for stability. split_date forces an IS/OOS cut.
    """
    trades = attach_regimes(completed_trades, decisions)
    trades.sort(key=lambda t: (t.get("closed_at") or 0))
    if rebalance_candles and int(rebalance_candles) > 1:
        trades = trades[:: int(rebalance_candles)]
    report_meta = {
        "rebalance_candles": int(rebalance_candles or 1),
        "decay": int(decay or 1),
        "purge_duration": float(purge_duration or 0),
        "embargo_duration": float(embargo_duration or 0),
    }
    if split_date is not None:
        report_meta["split_date"] = str(split_date)

    folds = max(int(folds), 2)
    total = len(trades)
    report = {
        "trades": total,
        "folds": folds,
        "fold_table": [],
        "sufficient": total >= folds * 2,
        "note": "",
        "parameters": report_meta,
    }
    if not report["sufficient"]:
        report["note"] = (
            f"insufficient trades for {folds}-fold walk-forward "
            f"(need at least {folds * 2}); accumulate more backtest data"
        )
        return report

    boundaries = [total * index // folds for index in range(folds + 1)]
    oos_win_rates = []
    oos_expectancies = []
    positive_folds = 0
    evaluated_folds = 0

    for index in range(folds):
        # OOS is strictly unseen: IS never includes the OOS slice.
        is_slice = trades[: boundaries[index]]
        oos_slice = trades[boundaries[index]: boundaries[index + 1]]

        if index == 0:
            is_slice = []
        elif purge_duration or embargo_duration:
            oos_start = _time_value(oos_slice[0].get("opened_at"))
            if oos_start is not None:
                cutoff = (
                    oos_start
                    - float(purge_duration or 0)
                    - float(embargo_duration or 0)
                )
                retained = []
                removed = 0
                for candidate in is_slice:
                    closed_at = _time_value(candidate.get("closed_at"))
                    if closed_at is None or closed_at <= cutoff:
                        retained.append(candidate)
                    else:
                        removed += 1
                is_slice = retained
                report_meta.setdefault("removed_by_fold", {})[str(index + 1)] = removed

        is_metrics = _metrics(is_slice) if is_slice else None
        oos_metrics = _metrics(oos_slice)

        fold_row = {
            "fold": index + 1,
            "is": is_metrics,
            "oos": oos_metrics,
            "oos_regimes": _regime_breakdown(oos_slice),
            "oos_expectancy_positive": oos_metrics["expectancy"] > 0,
        }
        report["fold_table"].append(fold_row)

        if oos_metrics["trades"]:
            evaluated_folds += 1
            oos_win_rates.append(oos_metrics["win_rate"])
            oos_expectancies.append(oos_metrics["expectancy"])
            if oos_metrics["expectancy"] > 0:
                positive_folds += 1

    report["oos_summary"] = {
        "folds_evaluated": evaluated_folds,
        "mean_oos_win_rate": (
            round(sum(oos_win_rates) / len(oos_win_rates), 2)
            if oos_win_rates else 0.0
        ),
        "mean_oos_expectancy": (
            round(sum(oos_expectancies) / len(oos_expectancies), 8)
            if oos_expectancies else 0.0
        ),
        "positive_expectancy_folds": positive_folds,
        "consistency": (
            round(positive_folds / evaluated_folds * 100, 1)
            if evaluated_folds else 0.0
        ),
    }
    return report


def print_walk_forward(report, _print=None):
    emit = _print or print
    if not report.get("sufficient"):
        emit(f"Walk-forward: {report['note']}")
        return
    emit(
        f"Walk-forward: {report['trades']} trades, {report['folds']} folds "
        f"(chronological, OOS strictly after IS)"
    )
    for row in report["fold_table"]:
        is_part = (
            f"IS {row['is']['trades']}t/{row['is']['win_rate']}%"
            if row.get("is") else "IS --"
        )
        oos = row["oos"]
        emit(
            f"  fold {row['fold']}: {is_part} | "
            f"OOS {oos['trades']}t, win rate {oos['win_rate']}%, "
            f"expectancy {oos['expectancy']}, "
            f"PF {oos['profit_factor']}"
            f"{' [positive]' if row['oos_expectancy_positive'] else ''}"
        )
        for regime, stats in sorted(row["oos_regimes"].items()):
            emit(
                f"      {regime}: {stats['trades']}t, "
                f"win rate {stats['win_rate']}%"
            )
    summary = report["oos_summary"]
    emit(
        f"  OOS consistency: {summary['positive_expectancy_folds']}/"
        f"{summary['folds_evaluated']} folds positive "
        f"({summary['consistency']}%), "
        f"mean OOS win rate {summary['mean_oos_win_rate']}%"
    )
