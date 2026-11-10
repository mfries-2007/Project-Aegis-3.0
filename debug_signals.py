import sys
sys.path.insert(0, 'E:\\Project-Aegis 3.0 - Copy')
import numpy as np
from market_data.candle_service import CandleService
from strategy.xrp_scalp.indicators.kalman import kalman_batch
from strategy.xrp_scalp.indicators.black_scholes import bs_batch

cs = CandleService()
candles = cs.load(symbol='XRPUSD', resolution='1m')
cutoff = candles[-1]['time'] - 30 * 24 * 3600
window = [c for c in candles if c['time'] >= cutoff]

n = len(window)
closes = np.array([float(c['close']) for c in window], dtype=np.float64)
highs = np.array([float(c['high']) for c in window], dtype=np.float64)
lows = np.array([float(c['low']) for c in window], dtype=np.float64)

fv, trend, dev = kalman_batch(closes, process_noise=5e-5, measurement_noise=0.005)
probs, _, _, _, bvols, drifts = bs_batch(closes, highs, lows, lookback=14, tp_r=3.0, sl_r=1.0)

print(f"N={n}")
print(f"Kalman trend: mean={trend.mean():.6f} std={trend.std():.6f} min={trend.min():.6f} max={trend.max():.6f}")
print(f"Kalman dev: mean={dev.mean():.6f} std={dev.std():.6f}")
print(f"|dev| > 0.004: {np.sum(np.abs(dev) > 0.004)} ({100*np.sum(np.abs(dev) > 0.004)/n:.1f}%)")
print(f"|dev| > 0.008: {np.sum(np.abs(dev) > 0.008)} ({100*np.sum(np.abs(dev) > 0.008)/n:.1f}%)")
print(f"BS prob: mean={probs.mean():.4f} std={probs.std():.4f}")
print(f"BS prob > 0.60: {np.sum(probs > 0.60)} ({100*np.sum(probs > 0.60)/n:.1f}%)")
print(f"BS prob > 0.50: {np.sum(probs > 0.50)} ({100*np.sum(probs > 0.50)/n:.1f}%)")
print(f"BS prob > 0.40: {np.sum(probs > 0.40)} ({100*np.sum(probs > 0.40)/n:.1f}%)")
print(f"Trend > 0.0001: {np.sum(trend > 0.0001)} ({100*np.sum(trend > 0.0001)/n:.1f}%)")
print(f"Trend < -0.0001: {np.sum(trend < -0.0001)} ({100*np.sum(trend < -0.0001)/n:.1f}%)")
print(f"Trend |> 0.0001: {np.sum(np.abs(trend) > 0.0001)} ({100*np.sum(np.abs(trend) > 0.0001)/n:.1f}%)")

# Check overlap: high dev AND high BS prob
high_dev = np.abs(dev) > 0.004
high_bs = probs > 0.60
print(f"\nHigh dev AND high BS: {np.sum(high_dev & high_bs)}")
print(f"High dev OR high BS: {np.sum(high_dev | high_bs)}")

# Check trend alignment
trend_bull = trend > 0.0001
trend_bear = trend < -0.0001
print(f"\nTrend bull: {np.sum(trend_bull)} ({100*np.sum(trend_bull)/n:.1f}%)")
print(f"Trend bear: {np.sum(trend_bear)} ({100*np.sum(trend_bear)/n:.1f}%)")
