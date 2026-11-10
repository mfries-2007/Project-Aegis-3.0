"""Test XRP swing strategy FVG on 5m timeframe"""
import os
import json
import sys

# Set environment vars for D8 config
os.environ['AEGIS_MIN_ENTRY_CONFIDENCE'] = '80'
os.environ['AEGIS_MAX_RISK_PER_TRADE'] = '0.005'
os.environ['AEGIS_MAX_OPEN_POSITIONS'] = '1'
os.environ['AEGIS_BACKTEST_ENTRY_LEG'] = 'REST'
os.environ['AEGIS_MAKER_FILL_PROBABILITY'] = '1.0'
os.environ['AEGIS_TP_EXIT_LEG'] = 'MAKER'
os.environ['AEGIS_SL_EXIT_LEG'] = 'MAKER'

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy
from backtesting.backtest_runner import BacktestRunner
from app.services.analysis_service import AnalysisService
from market_data.candle_service import CandleService
import json

# Load 5m candles
candles = CandleService().load(symbol="XRPUSD", resolution="5m")
if not candles:
    print("NO 5M CANDLES")
    sys.exit(2)

from datetime import datetime, timezone
dev_end = datetime(2026, 9, 16, tzinfo=timezone.utc).timestamp()
dev = [c for c in candles if c["time"] < dev_end]
holdout_n = len(candles) - len(dev)

if not dev:
    print("NO DEV CANDLES 5M")
    sys.exit(2)

print(f"5M dev candles: {len(dev)} (holdout: {holdout_n})")

analysis = AnalysisService()
runner = BacktestRunner(analysis)
runner.run(candles=dev, balance=100.0, symbol="XRPUSD", trade_mode="SWING", strategy="FVG")

report = runner.export()
print(f"\n=== 5M SWING FVG STRATEGY RESULTS ===")
print(f"Trades: {report.get('total_trades', 'N/A')}")
print(f"Win rate: {report.get('win_rate', 'N/A')}")
print(f"PF: {report.get('profit_factor', 'N/A')}")
print(f"Fee share of move: {report.get('fee_share_of_move', 'N/A')}")
print(f"Drawdown: {report.get('max_drawdown', 'N/A')}")
print(f"Trades/day: {report.get('trades_per_day', 'N/A')}")
print(f"Expectancy: {report.get('average_r', 'N/A')}")
print(f"Net PnL: {report.get('net_pnl', 'N/A')}")

# Save results
with open("data/reports/xrp_5m_fvg_test.json", "w") as f:
    json.dump(report, f, indent=2)
print("\nSaved to data/reports/xrp_5m_fvg_test.json")