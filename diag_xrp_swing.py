"""Diagnostic: run XRP SWING on a short window and dump per-trade detail.

Reproduces the nightly sweep's SWING leg on a 7-day window so the trade
list is small enough to inspect by hand, then prints per-strategy stats
and per-trade geometry (entry, stop, target, R outcome, fees, duration).
"""
import json
import os
import sys

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
MODE = "SWING"
DAYS = int(os.environ.get("DIAG_DAYS", "7"))
BALANCE = float(os.environ.get("DIAG_BALANCE", "100"))

analysis = AnalysisService()
cost_model = cost_model_for_leg(symbol=SYMBOL, mode=MODE)
runner = BacktestRunner(
    analysis,
    cost_model=cost_model,
    exit_policy=ExitPolicy.binary(),
)
candle_service = CandleService()
candles = candle_service.load(symbol=SYMBOL, resolution="1m")

last = candles[-1]["time"]
cutoff = last - DAYS * 24 * 3600
window = [c for c in candles if c["time"] >= cutoff]
print(f"window: {len(window)} candles, {DAYS}d, balance={BALANCE}")

result = runner.run(
    candles=window,
    balance=BALANCE,
    symbol=SYMBOL,
    trade_mode=MODE,
)

report = result.get("report") or {}
trades = (result.get("result") or {}).get("completed_trades") or []
print(f"completed_trades: {len(trades)}")
print()

# Per-strategy stats from the report's strategy_stats
ss = report.get("strategy_stats") or {}
print("=== PER-STRATEGY ===")
for name, stats in ss.items():
    print(
        f"  {name}: trades={stats.get('trades')} "
        f"WR={stats.get('win_rate')} PF={stats.get('profit_factor')} "
        f"pnl={stats.get('pnl')} fees={stats.get('fees')}"
    )
print()

print("=== PER-TRADE ===")
for t in trades:
    print(json.dumps(t, default=str))