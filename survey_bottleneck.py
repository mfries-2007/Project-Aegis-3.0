"""Deep survey to find Donchian bottleneck"""
import os
os.environ['AEGIS_QUIET']='1'
from market_data.candle_service import CandleService
from strategy.xrp.donchian import XRPDonchianBreakout
from strategy.donchian_breakout import _donchian
from indicators.atr import atr
from decision.risk.fee_wall import min_stop_fraction
from collections import Counter

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
last = candles[-1]['time']
cutoff = last - 100*24*3600
w = [c for c in candles if c['time'] >= cutoff]
print(f'Window: {len(w)} candles (100 days)')

s = XRPDonchianBreakout()
period = s.CHANNEL_PERIOD
stop_mult = s.STOP_ATR_MULT
min_stop = s.MIN_STOP_FRACTION
floor = min_stop_fraction()

stats = Counter()
reasons = Counter()

for i in range(period+30, len(w), 1):
    chunk = w[max(0,i-300):i+1]
    if len(chunk) < period+15:
        continue
    price = float(chunk[-1]['close'])
    ch_high, ch_low = _donchian(chunk, period)
    if ch_high is None:
        continue
    atr14 = atr(chunk, 14)
    if atr14 is None or atr14 <= 0:
        continue
    if price > ch_high:
        side = 'BUY'
        bl = ch_high
    elif price < ch_low:
        side = 'SELL'
        bl = ch_low
    else:
        continue
    stats['breakouts'] += 1
    stop_dist = max(stop_mult * atr14, 0.75 * abs(price - bl))
    if stop_dist < min_stop * price:
        reasons['fee_wall'] += 1
        continue
    if stop_dist < floor * price:
        reasons['engine_fee_wall'] += 1
        continue
    stats['passed'] += 1

print(f"\nBreakouts fired: {stats['breakouts']}")
print(f"Passed fee walls: {stats['passed']}")
print(f"Rejected by strategy fee wall: {reasons['fee_wall']}")
print(f"Rejected by engine fee wall: {reasons['engine_fee_wall']}")
print(f"Pass rate: {stats['passed']/max(stats['breakouts'],1)*100:.2f}%")
print(f"Breakouts/day: {stats['breakouts']/100:.1f}")
print(f"Passed/day: {stats['passed']/100:.1f}")
