"""Run XRP SWING under the frozen D8 config + structural fix.

D8 config (docs/XRP_SWING_PROCEDURE_2026_10_25.md):
    AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS
    AEGIS_MIN_ENTRY_CONFIDENCE=80
    AEGIS_BACKTEST_ENTRY_LEG=rest
    AEGIS_MAKER_FILL_PROBABILITY=1.0
    AEGIS_TP_EXIT_LEG=maker
    AEGIS_SL_EXIT_LEG=maker
    AEGIS_MAX_RISK_PER_TRADE=0.005

This run ALSO carries the 2026-10-31 structural fix (SWING trusts strategy
geometry when it clears the fee wall + TP floor). Usage:
    python run_d8.py <dev_days> <holdout_days> <balance>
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

D8_ENV = {
    "AEGIS_SESSION_ALLOWLIST_XRPUSD": "LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS",
    "AEGIS_MIN_ENTRY_CONFIDENCE": "80",
    "AEGIS_BACKTEST_ENTRY_LEG": "rest",
    "AEGIS_MAKER_FILL_PROBABILITY": "1.0",
    "AEGIS_TP_EXIT_LEG": "maker",
    "AEGIS_SL_EXIT_LEG": "maker",
    "AEGIS_MAX_RISK_PER_TRADE": "0.005",
}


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
        f"maxDD={report.get('max_drawdown')} turnover={report.get('turnover')}"
    )
    for name, stats in ss.items():
        print(
            f"    {name}: trades={stats.get('trades')} WR={stats.get('win_rate')} "
            f"PF={stats.get('profit_factor')} pnl={stats.get('pnl')} "
            f"fees={stats.get('fees')}"
        )
    return result


def main():
    dev_days = int(sys.argv[1]) if len(sys.argv) > 1 else 14
    holdout_days = int(sys.argv[2]) if len(sys.argv) > 2 else 7
    balance = float(sys.argv[3]) if len(sys.argv) > 3 else 100.0

    for k, v in D8_ENV.items():
        os.environ[k] = v

    candle_service = CandleService()
    candles = candle_service.load(symbol=SYMBOL, resolution="1m")
    last = candles[-1]["time"]
    dev_cutoff = last - (dev_days + holdout_days) * 24 * 3600
    holdout_cutoff = last - holdout_days * 24 * 3600

    dev = [c for c in candles if dev_cutoff <= c["time"] < holdout_cutoff]
    holdout = [c for c in candles if c["time"] >= holdout_cutoff]
    print(f"{SYMBOL} {MODE} D8 config | dev {dev_days}d: {len(dev)} | holdout {holdout_days}d: {len(holdout)}")
    run_window(dev, balance, f"DEV {dev_days}d")
    run_window(holdout, balance, f"HOLDOUT {holdout_days}d (untouched)")


if __name__ == "__main__":
    main()