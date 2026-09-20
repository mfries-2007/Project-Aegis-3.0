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
):
    """Write the compact export and register its reproducible experiment."""
    export = build_export(result, include_decisions=include_decisions)
    destination = Path(destination) if destination else _default_path(export)
    manifest = build_dataset_manifest(
        candles or [],
        export.get("symbol"),
        resolution=resolution,
        source_path=source_path,
    )
    experiment_id, _registry_path = register_experiment(
        manifest=manifest,
        symbol=export.get("symbol"),
        mode=export.get("mode"),
        parameters=parameters,
        cost_model=cost_model or _default_cost_model(export),
        result_summary=export.get("summary"),
        registry_dir=destination.parent / "experiments",
    )
    export["experiment_id"] = experiment_id
    export["dataset_manifest"] = manifest
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(
        json.dumps(export, indent=2, sort_keys=True), encoding="utf-8"
    )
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
