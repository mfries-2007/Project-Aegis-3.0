import sys
sys.path.insert(0, 'E:\\Project-Aegis 3.0 - Copy')
from strategy.xrp_scalp.xrp_scalp import XRPScalpStrategy
from market_data.candle_service import CandleService

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
w = candles[-500:]

s = XRPScalpStrategy()
signals = 0
valid = 0
rejection_reasons = {}
confidence_samples = []
dev_samples = []
trend_samples = []

for i in range(30, len(w) - 1):
    analysis = {
        'candles': w[:i+1],
        'indicators': {'atr14': 0.002},
        'balance': 2.0,
        'regime': 'TRENDING_BULL',
        'symbol': 'XRPUSD',
        'trade_mode': 'SCALP'
    }
    r = s.evaluate(analysis)
    if r.get('side'):
        signals += 1
        if r.get('valid'):
            valid += 1
        else:
            rejection_reasons[r.get('reason', '?')] = rejection_reasons.get(r.get('reason', '?'), 0) + 1

# Also check what the strategy computes internally
s2 = XRPScalpStrategy()
for i in range(30, 100):
    close = float(w[i]['close'])
    fv, trend = s2.kf.update(close)
    deviation = (close - fv) / fv if fv > 0 else 0.0
    if i < 40 or i % 10 == 0:
        print(f"i={i} close={close:.4f} fv={fv:.4f} trend={trend:.6f} dev={deviation:.4%} |dev|={abs(deviation):.4%}")
    confidence_samples.append((abs(deviation), abs(trend)))
    dev_samples.append(abs(deviation))
    trend_samples.append(abs(trend))

import numpy as np
print(f"\nTotal signals: {signals}")
print(f"Valid signals: {valid}")
print(f"Rejection reasons: {rejection_reasons}")
print(f"\nDev stats: mean={np.mean(dev_samples):.4%} p95={np.percentile(dev_samples, 95):.4%} p99={np.percentile(dev_samples, 99):.4%}")
print(f"Trend stats: mean={np.mean(trend_samples):.6f} p95={np.percentile(trend_samples, 95):.6f}")
print(f"|dev| < 0.002: {np.sum(np.array(dev_samples) < 0.002)}/{len(dev_samples)}")
print(f"|trend| > 0.00015: {np.sum(np.array(trend_samples) > 0.00015)}/{len(trend_samples)}")
