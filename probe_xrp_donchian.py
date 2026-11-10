"""Probe: count XRP Donchian breakouts through each filter stage.

Runs the XRP Donchian strategy on a window and reports how many breakouts
the detector finds, how many survive each gate, and how many the engine
actually fires. Isolates where the measured scan's 63 breakouts go.
"""
import os
import sys

from core.quiet import quiet_backtest
from app.services.analysis_service import AnalysisService
from strategy.xrp.donchian import XRPDonchianBreakout
from market_data.candle_service import CandleService

SYMBOL = "XRPUSD"
DAYS = int(os.environ.get("PROBE_DAYS", "14"))

analysis_service = AnalysisService()
candle_service = CandleService()
candles = candle_service.load(symbol=SYMBOL, resolution="1m")
last = candles[-1]["time"]
cutoff = last - DAYS * 24 * 3600
window = [c for c in candles if c["time"] >= cutoff]

strat = XRPDonchianBreakout()

detected = 0
valid = 0
reasons = {}

with quiet_backtest():
    for i, candle in enumerate(window):
        if i < 200:
            continue
        analysis = analysis_service.analyze(
            window[: i + 1],
            balance=100,
            timeframe="1m",
            symbol=SYMBOL,
            trade_mode="SWING",
            backtest=False,
        )
        if not isinstance(analysis, dict):
            continue
        brk = analysis.get("breakout") or {}
        if not brk.get("valid"):
            continue
        detected += 1
        result = strat.evaluate(analysis)
        if result.get("valid"):
            valid += 1
        else:
            r = result.get("reason", "?")
            reasons[r] = reasons.get(r, 0) + 1

print(f"window: {len(window)} candles, {DAYS}d")
print(f"breakouts detected: {detected}")
print(f"strategy valid:    {valid}")
print(f"refused reasons:")
for r, n in sorted(reasons.items(), key=lambda x: -x[1])[:10]:
    print(f"  {n:4d}  {r}")