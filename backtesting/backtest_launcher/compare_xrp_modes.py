"""Side-by-side comparison of the two XRP run exports (SCALP vs SWING).

Reads the two compact run exports produced by the XRP launchers and prints
per-strategy expectancy, fee share of move, and turnover so the two modes
can be read against each other rather than in isolation.

Run from the project root:
    python -m backtesting.backtest_launcher.compare_xrp_modes
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

# The compact run exports live next to the summary txt files in
# backtest_output/. The launchers write both from the same result dict.
# Primary source: the compact run exports the launchers register via
# save_run_export -> _default_path. These live in data/backtests/.
_DATA_DIR = Path(__file__).resolve().parent.parent.parent / "data"
DATA_BACKTESTS = _DATA_DIR / "backtests"
SCALP_EXPORT = DATA_BACKTESTS / "XRPUSD_SCALP_latest.json"
SWING_EXPORT = DATA_BACKTESTS / "XRPUSD_SWING_latest.json"

# Secondary fallback: standalone flat exports written alongside the summary
# txt files in backtest_output/ (only if a launcher was configured to write them).
_BACKTEST_OUTPUT = Path(__file__).resolve().parent.parent / "backtest_output"
SCALP_BACKUP = _BACKTEST_OUTPUT / "xrp_scalp_1m_30d_export.json"
SWING_BACKUP = _BACKTEST_OUTPUT / "xrp_swing_1m_30d_export.json"



def _load(export_path: Path, backup_path: Path) -> dict:
    """Read a compact export; fall back to the registered backtest JSON."""
    if export_path.exists():
        with export_path.open("r", encoding="utf-8") as handle:
            return json.load(handle)

    if backup_path.exists():
        with backup_path.open("r", encoding="utf-8") as handle:
            full = json.load(handle)
        # The registered export may be either a flat run-export shape
        # (with a top-level "summary" dict) or the nested runner shape
        # {"result": {...}, "report": {...}}. Handle both.
        if "summary" in full:
            # Flat run-export shape: summary is at the top level.
            return {
                "symbol": full.get("symbol"),
                "mode": full.get("mode"),
                "total_candles": full.get("total_candles"),
                "summary": full.get("summary", {}),
                "strategy_stats": full.get("strategy_stats", {}),
                "strategy_ranking": full.get("strategy_ranking", []),
                "cost_model": full.get("cost_model"),
                "exit_policy": full.get("exit_policy"),
                "decisions": full.get("decisions", []),
            }

        # Nested runner shape: read from result + report layers.
        report = full.get("report") or {}
        result = full.get("result") or {}
        return {
            "symbol": report.get("symbol") or result.get("symbol"),
            "mode": report.get("mode") or result.get("mode"),
            "total_candles": result.get("total_candles"),
            "summary": {
                "starting_balance": report.get("starting_balance"),
                "ending_balance": report.get("ending_balance"),
                "net_pnl": report.get("net_pnl"),
                "return_percent": report.get("return_percent"),
                "total_trades": report.get("total_trades"),
                "total_decisions": report.get("total_decisions"),
                "skipped": report.get("skipped"),
                "wins": report.get("wins"),
                "losses": report.get("losses"),
                "breakeven": report.get("breakeven"),
                "win_rate": report.get("win_rate"),
                "long_trades": report.get("long_trades"),
                "short_trades": report.get("short_trades"),
                "long_wins": report.get("long_wins"),
                "long_losses": report.get("long_losses"),
                "long_pnl": report.get("long_pnl"),
                "long_win_rate": report.get("long_win_rate"),
                "short_wins": report.get("short_wins"),
                "short_losses": report.get("short_losses"),
                "short_pnl": report.get("short_pnl"),
                "short_win_rate": report.get("short_win_rate"),
                "total_r": report.get("total_r"),
                "average_r": report.get("average_r"),
                "profit_factor": report.get("profit_factor"),
                "expectancy": report.get("expectancy"),
                "max_drawdown": report.get("max_drawdown"),
                "average_duration_minutes": report.get("average_duration_minutes"),
                "total_fees": report.get("total_fees"),
                "gross_pnl": report.get("gross_pnl"),
                "total_notional": report.get("total_notional"),
                "turnover": report.get("turnover"),
                "fee_per_trade": report.get("fee_per_trade"),
                "fee_share_of_move": report.get("fee_share_of_move"),
                "slippage_est": report.get("slippage_est"),
            },
            "strategy_stats": report.get("strategy_stats", {}),
            "strategy_ranking": full.get("strategy_performance", {}).get("ranking", []),
            "cost_model": result.get("cost_model"),
            "exit_policy": result.get("exit_policy"),
            "decisions": result.get("decisions", []),
        }

    raise FileNotFoundError(
        f"Neither export nor backup found for {export_path.name}"
    )


def _pct(value) -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.2f}%"
    except (TypeError, ValueError):
        return str(value)


def _money(value) -> str:
    if value is None:
        return "n/a"
    try:
        return f"${float(value):,.4f}"
    except (TypeError, ValueError):
        return str(value)


def _num(value, digits=4) -> str:
    if value is None:
        return "n/a"
    try:
        return f"{float(value):.{digits}f}"
    except (TypeError, ValueError):
        return str(value)


def compare_xrp_modes(
    scalp_path: Path = SCALP_EXPORT,
    swing_path: Path = SWING_EXPORT,
) -> dict:
    """Read both XRP run exports and return a side-by-side comparison dict.

    When one export is missing, its metrics are rendered as ``n/a`` so the
    comparison still prints the side that exists.
    """
    scalp = _load(scalp_path, SCALP_BACKUP) if scalp_path.exists() or SCALP_BACKUP.exists() else {}
    swing = _load(swing_path, SWING_BACKUP) if swing_path.exists() or SWING_BACKUP.exists() else {}

    s_sum = scalp.get("summary", {})
    w_sum = swing.get("summary", {})

    s_sum = scalp.get("summary", {}) if scalp else {}
    w_sum = swing.get("summary", {}) if swing else {}

    comparison = {
        "symbol": (scalp or {}).get("symbol") or (swing or {}).get("symbol"),
        "scalp_missing": not bool(scalp),
        "swing_missing": not bool(swing),
        "scalp": {
            "mode": (scalp or {}).get("mode"),
            "total_candles": (scalp or {}).get("total_candles"),
            "total_trades": s_sum.get("total_trades"),
            "wins": s_sum.get("wins"),
            "losses": s_sum.get("losses"),
            "win_rate": s_sum.get("win_rate"),
            "total_pnl": s_sum.get("net_pnl"),
            "return_percent": s_sum.get("return_percent"),
            "profit_factor": s_sum.get("profit_factor"),
            "expectancy": s_sum.get("expectancy"),
            "max_drawdown": s_sum.get("max_drawdown"),
            "gross_pnl": s_sum.get("gross_pnl"),
            "total_fees": s_sum.get("total_fees"),
            "fee_per_trade": s_sum.get("fee_per_trade"),
            "fee_share_of_move": s_sum.get("fee_share_of_move"),
            "turnover": s_sum.get("turnover"),
            "total_r": s_sum.get("total_r"),
            "average_r": s_sum.get("average_r"),
        },
        "swing": {
            "mode": (swing or {}).get("mode"),
            "total_candles": (swing or {}).get("total_candles"),
            "total_trades": w_sum.get("total_trades"),
            "wins": w_sum.get("wins"),
            "losses": w_sum.get("losses"),
            "win_rate": w_sum.get("win_rate"),
            "total_pnl": w_sum.get("net_pnl"),
            "return_percent": w_sum.get("return_percent"),
            "profit_factor": w_sum.get("profit_factor"),
            "expectancy": w_sum.get("expectancy"),
            "max_drawdown": w_sum.get("max_drawdown"),
            "gross_pnl": w_sum.get("gross_pnl"),
            "total_fees": w_sum.get("total_fees"),
            "fee_per_trade": w_sum.get("fee_per_trade"),
            "fee_share_of_move": w_sum.get("fee_share_of_move"),
            "turnover": w_sum.get("turnover"),
            "total_r": w_sum.get("total_r"),
            "average_r": w_sum.get("average_r"),
        },
    }

    return comparison


def print_comparison(comparison: dict) -> None:
    """Print a side-by-side table of the two XRP modes."""
    scalp = comparison.get("scalp", {})
    swing = comparison.get("swing", {})

    print()
    print("=" * 78)
    sym = comparison.get("symbol") or "XRPUSD"
    print(f"XRPUSD MODE COMPARISON:  SCALP  vs  SWING")
    print(f"symbol: {sym}")
    if comparison.get("scalp_missing"):
        print("NOTE: SCALP export missing — scalp metrics shown as n/a.")
    if comparison.get("swing_missing"):
        print("NOTE: SWING export missing — swing metrics shown as n/a.")
    print("=" * 78)
    print()
    print(f"{'METRIC':<26}{'SCALP':>22}{'SWING':>22}")
    print("-" * 70)

    rows = [
        ("total_candles", _num(scalp.get("total_candles"), 0), _num(swing.get("total_candles"), 0)),
        ("total_trades", _num(scalp.get("total_trades"), 0), _num(swing.get("total_trades"), 0)),
        ("wins", _num(scalp.get("wins"), 0), _num(swing.get("wins"), 0)),
        ("losses", _num(scalp.get("losses"), 0), _num(swing.get("losses"), 0)),
        ("win_rate", _pct(scalp.get("win_rate")), _pct(swing.get("win_rate"))),
        ("total_pnl (net)", _money(scalp.get("total_pnl")), _money(swing.get("total_pnl"))),
        ("return_percent", _pct(scalp.get("return_percent")), _pct(swing.get("return_percent"))),
        ("total_r", _num(scalp.get("total_r"), 2), _num(swing.get("total_r"), 2)),
        ("average_r", _num(scalp.get("average_r"), 4), _num(swing.get("average_r"), 4)),
        ("profit_factor", _num(scalp.get("profit_factor"), 4), _num(swing.get("profit_factor"), 4)),
        ("expectancy", _money(scalp.get("expectancy")), _money(swing.get("expectancy"))),
        ("max_drawdown", _money(scalp.get("max_drawdown")), _money(swing.get("max_drawdown"))),
        ("gross_pnl", _money(scalp.get("gross_pnl")), _money(swing.get("gross_pnl"))),
        ("total_fees", _money(scalp.get("total_fees")), _money(swing.get("total_fees"))),
        ("fee_per_trade", _money(scalp.get("fee_per_trade")), _money(swing.get("fee_per_trade"))),
        ("fee_share_of_move", _pct(scalp.get("fee_share_of_move")), _pct(swing.get("fee_share_of_move"))),
        ("turnover", _num(scalp.get("turnover"), 2) + "x", _num(swing.get("turnover"), 2) + "x"),
    ]

    for label, left, right in rows:
        print(f"{label:<26}{left:>22}{right:>22}")

    print("-" * 70)
    print()
    print("READING GUIDE:")
    print("  - fee_share_of_move: share of gross PnL eaten by fees. Lower is better.")
    print("  - turnover: how many times the account turns over per unit of time.")
    print("  - expectancy: average R-multiple per trade (in $ terms).")
    print("  - profit_factor > 1.0 means gross_profit > gross_loss.")
    print()


if __name__ == "__main__":
    comparison = compare_xrp_modes()
    print_comparison(comparison)
