"""Per-trade detail dump for XRP Donchian Breakout on a slice.

Prints every completed Donchian trade with its entry factors so a
win/loss filter can be derived from the data on DEV ONLY. The holdout
is never used to choose parameters.

    python dump_donchian.py 60 100
"""
import json
import os
import sys

os.environ["AEGIS_QUIET"] = "1"

from app.services.analysis_service import AnalysisService
from backtesting.backtest_runner import BacktestRunner
from backtesting.cost_model import cost_model_for_leg
from decision.exit_policy import ExitPolicy
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
BALANCE = float(sys.argv[2]) if len(sys.argv) > 2 else 100.0
CACHE = "data/reports/xrp_donchian_trades.json"

candle_service = CandleService()
candles = candle_service.load(symbol=SYMBOL, resolution="1m")
last = candles[-1]["time"]
cutoff = last - DAYS * 24 * 3600
window = [c for c in candles if c["time"] >= cutoff]

report = None
trades = None
if os.path.exists(CACHE):
    with open(CACHE) as fh:
        cached = json.load(fh)
    if cached.get("days") == DAYS and cached.get("balance") == BALANCE:
        report = cached.get("report")
        trades = cached.get("trades")
        print(f"(cached {DAYS}d / {BALANCE})")

if trades is None:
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
    trades = report.get("trade_summaries") or report.get("completed_trades") or []
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w") as fh:
        json.dump({"days": DAYS, "balance": BALANCE,
                   "report": report, "trades": trades}, fh)
    print(f"(ran and cached {DAYS}d / {BALANCE})")

db = [t for t in trades if "donchian" in str(t.get("strategy", "")).lower()]
print(f"total_trades={report.get('total_trades')} WR={report.get('win_rate')}% "
      f"PF={report.get('profit_factor')} net={report.get('net_pnl')}")
print(f"Donchian trades: {len(db)}")
print()
print(f"{'reason':13s} {'R':>6s} {'pnl':>8s} {'conf':>6s} {'durH':>6s} "
      f"{'rsi':>7s} {'atr14%':>7s} {'adx':>5s} {'regime':>12s} {'stop%':>6s} {'vol':>7s}")
for t in sorted(db, key=lambda x: x.get("r_multiple", 0)):
    ef = t.get("entry_factors") or {}
    sl = t.get("stop_loss")
    entry = t.get("entry")
    stop_pct = (abs(entry - sl) / entry * 100) if (entry and sl) else 0
    vol = ef.get("volume_bucket_ratio")
    conf = t.get("confidence")
    try:
        conf_s = f"{float(conf):6.0f}"
    except (TypeError, ValueError):
        conf_s = f"{str(conf):>6s}"
    print(
        f"{str(t.get('exit_reason')):13s} {t.get('r_multiple', 0):+6.2f} "
        f"{t.get('pnl', 0):+8.4f} {conf_s} "
        f"{t.get('duration_hours', 0):6.1f} "
        f"{ef.get('rsi14', float('nan')):7.2f} "
        f"{ef.get('atr14', float('nan'))*100:7.3f} "
        f"{ef.get('adx14', float('nan')):5.1f} "
        f"{str(t.get('regime')):12s} {stop_pct:6.3f} "
        f"{vol if vol is not None else float('nan'):7.2f}"
    )