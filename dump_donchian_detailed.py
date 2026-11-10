"""Detailed trade dump with duration, PnL, entry, exit for XRP Donchian.

Logs every Donchian trade with full details for quant analysis.

    python dump_donchian_detailed.py 100 2
"""
import os
import sys
import json
from datetime import datetime, timezone

os.environ["AEGIS_QUIET"] = "1"

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 100
BALANCE = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0

candle_service = CandleService()
candles = candle_service.load(symbol=SYMBOL, resolution="1m")
last = candles[-1]["time"]
cutoff = last - DAYS * 24 * 3600
window = [c for c in candles if c["time"] >= cutoff]

analysis = AnalysisService()
cost_model = cost_model_for_leg(symbol=SYMBOL, mode="SCALP")
runner = BacktestRunner(
    analysis,
    cost_model=cost_model,
    exit_policy=ExitPolicy.binary(),
)
result = runner.run(
    candles=window,
    balance=BALANCE,
    symbol=SYMBOL,
    trade_mode="SCALP",
)
report = result.get("report") or {}
trades = report.get("trade_summaries") or []

db = [t for t in trades if "donchian" in str(t.get("strategy", "")).lower()]
print(f"Total trades: {report.get('total_trades')} | Donchian: {len(db)}")
print(f"Balance: ${BALANCE} | WR: {report.get('win_rate')}% | PF: {report.get('profit_factor')} | Net: ${report.get('net_pnl')}")

print("\n" + "="*120)
print(f"{'#':>3} {'Side':>4} {'Entry':>10} {'Exit':>10} {'SL':>10} {'TP':>10} {'PnL($)':>10} {'R':>6} {'Dur(min)':>10} {'Dur(h)':>8} {'Reason':>12} {'Conf':>5} {'RSI':>6} {'ATR%':>7} {'ADX':>6}")
print("="*120)

for i, t in enumerate(db, 1):
    ef = t.get("entry_factors") or {}
    entry_time = datetime.fromtimestamp(t.get("opened_at", 0), tz=timezone.utc).strftime("%m/%d %H:%M")
    exit_time = datetime.fromtimestamp(t.get("closed_at", 0), tz=timezone.utc).strftime("%m/%d %H:%M")
    dur_min = t.get("duration_minutes", 0)
    dur_h = t.get("duration_hours", 0)
    print(f"{i:>3} {t.get('side', ''):>4} {t.get('entry', 0):>10.5f} {t.get('exit', 0):>10.5f} "
          f"{t.get('stop_loss', 0):>10.5f} {t.get('take_profit', 0):>10.5f} "
          f"{t.get('pnl', 0):>10.4f} {t.get('r_multiple', 0):>6.2f} "
          f"{dur_min:>10.0f} {dur_h:>8.2f} {t.get('exit_reason', ''):>12} "
          f"{t.get('confidence', 0):>5.0f} {ef.get('rsi14', 0):>6.1f} "
          f"{ef.get('atr14', 0)*100/t.get('entry', 1):>7.3f} {ef.get('adx14', 0):>6.1f}")
    print(f"     Entry: {entry_time} UTC | Exit: {exit_time} UTC")

print("="*120)
wins = [t for t in db if (t.get('r_multiple') or 0) > 0]
losses = [t for t in db if (t.get('r_multiple') or 0) <= 0]
print(f"Winners: {len(wins)} ({len(wins)/len(db)*100:.1f}%) | Losers: {len(losses)} ({len(losses)/len(db)*100:.1f}%)")
print(f"Avg winner R: {sum(t.get('r_multiple',0) for t in wins)/len(wins):.2f} | Avg loser R: {sum(t.get('r_multiple',0) for t in losses)/len(losses):.2f}")
print(f"Avg duration winner: {sum(t.get('duration_minutes',0) for t in wins)/len(wins):.1f} min | Avg duration loser: {sum(t.get('duration_minutes',0) for t in losses)/len(losses):.1f} min")
