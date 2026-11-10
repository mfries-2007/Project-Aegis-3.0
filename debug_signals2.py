import sys
sys.path.insert(0, 'E:\\Project-Aegis 3.0 - Copy')
import numpy as np
from market_data.candle_service import CandleService
from strategy.xrp_scalp.indicators.kalman import kalman_batch

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
cutoff = candles[-1]['time'] - 30 * 24 * 3600
window = [c for c in candles if c['time'] >= cutoff]

n = len(window)
closes = np.array([float(c['close']) for c in window], dtype=np.float64)
highs = np.array([float(c['high']) for c in window], dtype=np.float64)
lows = np.array([float(c['low']) for c in window], dtype=np.float64)

fv, trend, dev = kalman_batch(closes, process_noise=3e-5, measurement_noise=0.003)

print(f"N={n}")
print(f"Kalman trend: mean={trend.mean():.6f} std={trend.std():.6f}")
print(f"Trend > 0.00015: {np.sum(trend > 0.00015)} ({100*np.sum(trend > 0.00015)/n:.2f}%)")
print(f"Trend < -0.00015: {np.sum(trend < -0.00015)} ({100*np.sum(trend < -0.00015)/n:.2f}%)")
print(f"|Trend| > 0.00015: {np.sum(np.abs(trend) > 0.00015)} ({100*np.sum(np.abs(trend) > 0.00015)/n:.2f}%)")
print(f"Kalman dev: std={dev.std():.6f}")
print(f"|dev| < 0.001: {np.sum(np.abs(dev) < 0.001)} ({100*np.sum(np.abs(dev) < 0.001)/n:.2f}%)")
print(f"|dev| < 0.002: {np.sum(np.abs(dev) < 0.002)} ({100*np.sum(np.abs(dev) < 0.002)/n:.2f}%)")

# Check overlap: strong trend AND close to FV
strong_trend = np.abs(trend) > 0.00015
close_to_fv = np.abs(dev) < 0.002
print(f"\nStrong trend AND close to FV: {np.sum(strong_trend & close_to_fv)}")
print(f"Strong trend: {np.sum(strong_trend)}")
print(f"Close to FV: {np.sum(close_to_fv)}")

# Check ATR
atr = np.zeros(n)
tr = np.zeros(n)
for i in range(1, n):
    dc = closes[i-1]
    tr[i] = max(highs[i]-lows[i], abs(highs[i]-dc), abs(lows[i]-dc))
period = 14
atr[period] = tr[1:period+1].mean()
for i in range(period+1, n):
    atr[i] = (atr[i-1]*(period-1) + tr[i])/period

atr_pct = atr / closes
print(f"\nATR%: mean={atr_pct.mean():.6f} median={np.median(atr_pct):.6f}")
print(f"ATR% < 0.010: {np.sum(atr_pct < 0.010)} ({100*np.sum(atr_pct < 0.010)/n:.2f}%)")
print(f"ATR% > 0.0003: {np.sum(atr_pct > 0.0003)} ({100*np.sum(atr_pct > 0.0003)/n:.2f}%)")
