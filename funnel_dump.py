"""Dump the engine's FUNNEL counters after a backtest run.

The decision engine already counts every gate (FUNNEL dict in
decision/decision_engine.py). This runs a normal fast backtest and prints
the breakdown so the binding constraint is visible without instrumenting
anything new.

    python funnel_dump.py XRPUSD SCALP 7 100
"""
import os
import sys

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from decision.research_hook import set_recorder, clear
from decision import decision_engine
from market_data.candle_service import CandleService

SYMBOL = sys.argv[1] if len(sys.argv) > 1 else "XRPUSD"
MODE = sys.argv[2] if len(sys.argv) > 2 else "SWING"
DAYS = int(sys.argv[3]) if len(sys.argv) > 3 else 7
BALANCE = float(sys.argv[4]) if len(sys.argv) > 4 else 100.0


class NullRecorder:
    def capture(self, **kw):
        return False


def main():
    candle_service = CandleService()
    candles = candle_service.load(symbol=SYMBOL, resolution="1m")
    last = candles[-1]["time"]
    cutoff = last - DAYS * 24 * 3600
    window = [c for c in candles if c["time"] >= cutoff]

    analysis = AnalysisService()
    cost_model = cost_model_for_leg(symbol=SYMBOL, mode=MODE)
    runner = BacktestRunner(
        analysis,
        cost_model=cost_model,
        exit_policy=ExitPolicy.binary(),
    )

    set_recorder(NullRecorder())
    # FUNNEL is a module-level dict; snapshot its keys before the run so
    # the delta is attributable to this run alone.
    before = dict(decision_engine.FUNNEL)
    result = runner.run(
        candles=window,
        balance=BALANCE,
        symbol=SYMBOL,
        trade_mode=MODE,
    )
    clear()

    report = result.get("report") or {}
    delta = {k: decision_engine.FUNNEL[k] - before.get(k, 0)
             for k in decision_engine.FUNNEL}
    print(f"--- {SYMBOL} {MODE} {DAYS}d ({len(window)} candles) ---")
    print(f"  trades={report.get('total_trades')} WR={report.get('win_rate')}% "
          f"PF={report.get('profit_factor')} net={report.get('net_pnl')} "
          f"expectancy={report.get('expectancy')}")
    print("  FUNNEL delta:")
    for k, v in sorted(delta.items(), key=lambda x: -x[1]):
        print(f"    {k}: {v}")


if __name__ == "__main__":
    main()