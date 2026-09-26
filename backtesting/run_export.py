"""Compact JSON export of a backtest run result.

The saved file keeps everything needed for evidence review and AI
learning (identity, summary metrics, strategy ranking with long/short
splits, walk-forward OOS summary, and the full factor-rich per-trade
ledger) and drops the two things that made saved runs tens of MB:

- per-candle decisions (80k candles -> tens of MB of noise)
- duplicate free-text validator output

Set ``--full`` style verbosity by passing ``include_decisions=True``.
"""

import json
from pathlib import Path

from config.instruments import get_spec
from core.paths import DATA_DIR
from backtesting.dated_export import archive_export, trade_ranking
from backtesting.bootstrap import bootstrap_expectancy
from backtesting.dataset_manifest import build_dataset_manifest
from backtesting.experiment_registry import register_experiment


def build_export(result, include_decisions=False):
    """Reduce a BacktestRunner.run() result to a compact dict."""
    run = result.get("result", {})
    report = result.get("report", {})
    performance = result.get("strategy_performance", {})

    symbol = report.get("symbol") or run.get("symbol")
    spec = get_spec(symbol) if symbol else None

    export = {
        "symbol": symbol,
        "mode": report.get("mode") or run.get("mode"),
        "candles": run.get("total_candles"),
        "instrument": {
            "lot_size": spec.lot_size if spec else None,
            "tick_size": spec.tick_size if spec else None,
        },
        "summary": {
            key: report.get(key)
            for key in (
                "starting_balance",
                "ending_balance",
                "net_pnl",
                "return_percent",
                "total_trades",
                "total_decisions",
                "skipped",
                "wins",
                "losses",
                "breakeven",
                "win_rate",
                "long_trades",
                "short_trades",
                "long_wins",
                "long_losses",
                "long_pnl",
                "long_win_rate",
                "short_wins",
                "short_losses",
                "short_pnl",
                "short_win_rate",
                "total_r",
                "average_r",
                "profit_factor",
                "expectancy",
                "max_drawdown",
                "average_duration_minutes",
                "total_fees",
                "gross_pnl",
                "total_notional",
                "turnover",
                "fee_per_trade",
                "fee_share_of_move",
                "slippage_est",
            )
        },
        "strategy_stats": report.get("strategy_stats", {}),
        "strategy_ranking": performance.get("ranking", []),
        "trade_summaries": report.get("trade_summaries", []),
    }

    if include_decisions:
        export["decisions"] = run.get("decisions", [])

    return export


def save_run_export(
    result,
    destination=None,
    include_decisions=False,
    candles=None,
    resolution=None,
    source_path=None,
    parameters=None,
    cost_model=None,
    research=None,
):
    """Write the compact export and register its reproducible experiment.

    Also computes the bootstrap expectancy CI and registers the run's
    headline claim in the experiment registry as
    result_summary.p_values["net_expectancy_positive"] = P(expectancy <=
    0). The multiple-testing audit (backtesting.multiple_testing) reads
    exactly this field, so every run automatically joins the BH family —
    no launcher can quietly avoid the correction.
    """
    export = build_export(result, include_decisions=include_decisions)
    if research:
        export["research"] = research

    # Registry claim + CI: the family audit needs p-values on every run.
    ci = bootstrap_expectancy(
        (result.get("report") or {}).get("trade_summaries") or []
    )
    if ci.get("trades"):
        export["expectancy_ci"] = ci

    destination = destination or _default_path(export)

    manifest = build_dataset_manifest(
        candles or [],
        export.get("symbol"),
        resolution=resolution,
        source_path=source_path,
    )
    summary = dict(export.get("summary") or {})
    if ci.get("trades"):
        summary["p_values"] = {
            "net_expectancy_positive": ci.get("prob_expectancy_leq_zero", 1.0)
        }
    experiment_id, _registry_path = register_experiment(
        manifest=manifest,
        symbol=export.get("symbol"),
        mode=export.get("mode"),
        parameters=parameters,
        cost_model=cost_model or _default_cost_model(export),
        result_summary=summary,
        registry_dir=destination.parent / "experiments",
    )
    export["experiment_id"] = experiment_id
    export["dataset_manifest"] = manifest
    export["trade_ranking"] = trade_ranking(
        export.get("trade_summaries") or []
    )
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(export, indent=2, sort_keys=True), encoding="utf-8"
    )
    # Round archive: same bytes under data/backtests/output/<dd-mm-yyyy_HHMM>/
    archive_export(export, destination)
    return destination


def _default_cost_model(export):
    summary = export.get("summary", {})
    return {
        "fee_per_trade": summary.get("fee_per_trade"),
        "total_fees": summary.get("total_fees"),
        "slippage_est": summary.get("slippage_est"),
        "fee_instrument_source": "config.instruments",
    }


def _default_path(export):
    symbol = export.get("symbol") or "UNKNOWN"
    mode = export.get("mode") or "UNKNOWN"
    return DATA_DIR / "backtests" / f"{symbol}_{mode}_latest.json"
