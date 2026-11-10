"""Compact runner: run XRP SWING on a window and print a one-line summary.

Usage:
    python run_xrp_swing.py <dev_days> <holdout_days> <balance>

Loads the last (dev+holdout) days of 1m XRP candles, runs SWING on the
dev slice, prints per-strategy stats. The holdout slice is NOT used for
tuning; it is reserved for the frozen candidate's final evaluation.
"""
import os
import sys

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
MODE = "SWING"


def run_window(candles, balance, label):
    analysis = AnalysisService()
    cost_model = cost_model_for_leg(symbol=SYMBOL, mode=MODE)
    runner = BacktestRunner(
        analysis,
        cost_model=cost_model,
        exit_policy=ExitPolicy.binary(),
    )
    result = runner.run(
        candles=candles,
        balance=balance,
        symbol=SYMBOL,
        trade_mode=MODE,
    )
    report = result.get("report") or {}
    ss = report.get("strategy_stats") or {}
    print(f"--- {label} ({len(candles)} candles) ---")
    print(
        f"  total_trades={report.get('total_trades')} "
        f"WR={report.get('win_rate')}% PF={report.get('profit_factor')} "
        f"net={report.get('net_pnl')} gross={report.get('gross_pnl')} "
        f"fees={report.get('total_fees')} expectancy={report.get('expectancy')} "
        f"maxDD={report.get('max_drawdown')}"
    )
    for name, stats in ss.items():
        print(
            f"    {name}: trades={stats.get('trades')} WR={stats.get('win_rate')} "
            f"PF={stats.get('profit_factor')} pnl={stats.get('pnl')}"
        )
    return result


def main():
    dev_days = int(sys.argv[1]) if len(sys.argv) > 1 else 14
    holdout_days = int(sys.argv[2]) if len(sys.argv) > 2 else 7
    balance = float(sys.argv[3]) if len(sys.argv) > 3 else 100.0

    candle_service = CandleService()
    candles = candle_service.load(symbol=SYMBOL, resolution="1m")
    last = candles[-1]["time"]
    dev_cutoff = last - (dev_days + holdout_days) * 24 * 3600
    holdout_cutoff = last - holdout_days * 24 * 3600

    dev = [c for c in candles if dev_cutoff <= c["time"] < holdout_cutoff]
    holdout = [c for c in candles if c["time"] >= holdout_cutoff]
    print(f"dev {dev_days}d: {len(dev)} | holdout {holdout_days}d: {len(holdout)}")
    run_window(dev, balance, f"DEV {dev_days}d")
    run_window(holdout, balance, f"HOLDOUT {holdout_days}d (untouched)")


if __name__ == "__main__":
    main()