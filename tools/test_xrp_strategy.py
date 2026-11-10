"""Quick test of XRP swing strategy with max open positions=2 and min confidence=80"""
import os
os.environ['AEGIS_MAX_OPEN_POSITIONS'] = '2'
os.environ['AEGIS_MIN_ENTRY_CONFIDENCE'] = '80'
import sys
sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy
from backtesting.backtest_runner import BacktestRunner
from app.services.analysis_service import AnalysisService
from market_data.candle_service import CandleService
import json

candles = CandleService().load(symbol="XRPUSD", resolution="1m")
if not candles:
    print("NO CANDLES")
    sys.exit(2)

from datetime import datetime, timezone
dev_end = datetime(2026, 9, 16, tzinfo=timezone.utc).timestamp()
dev = [c for c in candles if c["time"] < dev_end]
holdout_n = len(candles) - len(dev)

if not dev:
    print("NO DEV CANDLES")
    sys.exit(2)

analysis = AnalysisService()
runner = BacktestRunner(analysis)
runner.run(candles=dev, balance=100.0, symbol="XRPUSD", trade_mode="SWING")

# Print summary
report = runner.export()
print(f"\n=== QUICK TEST RESULTS ===")
print(f"Trades: {report.get('trades', 'N/A')}")
if "win_rate" in report:
    print(f"Win rate: {report.get('win_rate')}")
if "pf" in report:
    print(f"PF: {report.get('pf')}")
if "fee_share" in report:
    print(f"Fee share: {report.get('fee_share')}")
if "drawdown" in report:
    print(f"Drawdown: {report.get('drawdown')}")
if "expectancy" in report:
    print(f"Expectancy: {report.get('expectancy')}")
if "trades_per_day" in report:
    print(f"Trades/day: {report.get('trades_per_day')}")

# Save for inspection
with open("data/reports/xrp_dev_quick_test.json", "w") as f:
    json.dump(report, f, indent=2)
print("\nSaved to data/reports/xrp_dev_quick_test.json")