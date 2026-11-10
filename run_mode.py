"""Generic dev/holdout runner for any symbol + mode.

Usage:
    python run_mode.py <symbol> <mode> <dev_days> <holdout_days> <balance>

Loads 1m candles for the symbol, runs the mode on the dev slice and on
the untouched holdout slice, printing per-strategy stats for each. The
holdout is NEVER used to choose parameters; it is the frozen candidate's
final evaluation.
"""
import os
import sys

# D11 admission gate: backtesting/backtest_engine.py reads
# AEGIS_MIN_ENTRY_CONFIDENCE AT IMPORT TIME, so this must be set before
# any engine module is imported. argv[6] lets a sweep set it from the
# command line; unset = legacy 0.0 (gate disabled), byte-identical to
# every run that does not pass it.
_CONF = sys.argv[6] if len(sys.argv) > 6 else ""
if _CONF:
    os.environ["AEGIS_MIN_ENTRY_CONFIDENCE"] = _CONF

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from market_data.candle_service import CandleService

SYMBOL = sys.argv[1] if len(sys.argv) > 1 else "XRPUSD"
MODE = sys.argv[2] if len(sys.argv) > 2 else "SWING"
DEV_DAYS = int(sys.argv[3]) if len(sys.argv) > 3 else 14
HOLDOUT_DAYS = int(sys.argv[4]) if len(sys.argv) > 4 else 7
BALANCE = float(sys.argv[5]) if len(sys.argv) > 5 else 100.0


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
    candle_service = CandleService()
    candles = candle_service.load(symbol=SYMBOL, resolution="1m")
    last = candles[-1]["time"]
    dev_cutoff = last - (DEV_DAYS + HOLDOUT_DAYS) * 24 * 3600
    holdout_cutoff = last - HOLDOUT_DAYS * 24 * 3600

    dev = [c for c in candles if dev_cutoff <= c["time"] < holdout_cutoff]
    holdout = [c for c in candles if c["time"] >= holdout_cutoff]
    print(f"{SYMBOL} {MODE} | dev {DEV_DAYS}d: {len(dev)} | holdout {HOLDOUT_DAYS}d: {len(holdout)} | min_conf={_CONF or 'legacy off'}")
    run_window(dev, BALANCE, f"DEV {DEV_DAYS}d")
    run_window(holdout, BALANCE, f"HOLDOUT {HOLDOUT_DAYS}d (untouched)")


if __name__ == "__main__":
    main()