"""Python-only backtest mirroring the numba kernel for debugging."""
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
volumes = np.array([float(c.get('volume', 0.0) or 0.0) for c in window], dtype=np.float64)

# Parameters (matching strategy)
TP_R = 1.0
MIN_STOP_FRACTION = 0.0200
FEE_RATE = 0.00059
MAX_HOLD_CANDLES = 60
COOLDOWN_CANDLES = 30
DEV_LOOKBACK = 300
DEV_PERCENTILE = 90
ORDER_FLOW_MIN = 0.65
VOLATILITY_MIN = 0.0003
VOLATILITY_MAX = 0.010
TREND_STRENGTH_MIN = 0.00015
DEV_MULT_RANGING = 1.0
DEV_MULT_TRENDING = 0.5
MIN_CONFIDENCE = 80
LEVERAGE = 25

MAKER_FEE_RATE = FEE_RATE * 0.4
TAKER_FEE_RATE = FEE_RATE

# Indicators
fv, trend, dev = kalman_batch(closes, process_noise=3e-5, measurement_noise=0.003)
probs, _, _, _, bvols, drifts = bs_batch(closes, highs, lows, lookback=14, tp_r=TP_R, sl_r=1.0)

atr14 = np.zeros(n)
tr = np.zeros(n)
for i in range(1, n):
    dc = closes[i-1]
    tr[i] = max(highs[i]-lows[i], abs(highs[i]-dc), abs(lows[i]-dc))
period = 14
atr14[period] = tr[1:period+1].mean()
for i in range(period+1, n):
    atr14[i] = (atr14[i-1]*(period-1) + tr[i])/period

regimes = np.zeros(n, dtype=np.int64)
for i in range(300, n):
    t = trend[i]
    if t > 0.0002:
        regimes[i] = 1
    elif t < -0.0002:
        regimes[i] = 2

# Simulate
position = 0
entry_price = 0.0
stop_price = 0.0
target_price = 0.0
entry_candle = 0
last_signal = -COOLDOWN_CANDLES - 1
balance = 100.0

dev_hist = np.empty(DEV_LOOKBACK, dtype=np.float64)
dev_hist_count = 0

trades = []
signal_attempts = 0
filtered_out = {'no_signal': 0, 'confidence': 0, 'fee': 0, 'liq': 0, 'cooldown': 0, 'vol': 0}

for i in range(300, n):
    c = closes[i]
    if c <= 0:
        continue

    # Exit check
    if position != 0:
        hit = False
        exit_px = 0.0
        if position == 1:
            if lows[i] <= stop_price:
                hit = True
                exit_px = stop_price
            elif highs[i] >= target_price:
                hit = True
                exit_px = target_price
        else:
            if highs[i] >= stop_price:
                hit = True
                exit_px = stop_price
            elif lows[i] <= target_price:
                hit = True
                exit_px = target_price

        if not hit and (i - entry_candle) >= MAX_HOLD_CANDLES:
            hit = True
            exit_px = c

        if hit:
            gross = (exit_px - entry_price) if position == 1 else (entry_price - exit_px)
            entry_fee = entry_price * MAKER_FEE_RATE
            exit_fee = exit_px * TAKER_FEE_RATE
            net = gross - entry_fee - exit_fee
            balance += net
            trades.append((entry_price, exit_px, position, net, i - entry_candle))
            position = 0
            last_signal = i
            continue

    if position != 0:
        continue

    # Cooldown
    if i - last_signal < COOLDOWN_CANDLES:
        filtered_out['cooldown'] += 1
        continue

    # Vol filter
    atr = atr14[i]
    atr_pct = atr / c if c > 0 else 0.0
    if atr_pct < VOLATILITY_MIN or atr_pct > VOLATILITY_MAX:
        filtered_out['vol'] += 1
        continue

    # Kalman
    f = fv[i]
    t = trend[i]
    d = dev[i]

    # Deviation history
    if dev_hist_count < DEV_LOOKBACK:
        dev_hist[dev_hist_count] = d
        dev_hist_count += 1
    else:
        dev_hist = np.roll(dev_hist, -1)
        dev_hist[DEV_LOOKBACK - 1] = d

    if dev_hist_count >= 50:
        tmp = np.sort(np.abs(dev_hist[:dev_hist_count]))
        k = int(DEV_PERCENTILE / 100.0 * (dev_hist_count - 1))
        dev_thresh = tmp[min(k, dev_hist_count - 1)]
    else:
        dev_thresh = 0.006
    dev_thresh = max(dev_thresh, 0.006)

    # Regime
    reg = regimes[i]
    is_ranging = reg == 0
    is_trending_bull = reg == 1
    is_trending_bear = reg == 2

    dev_mult = DEV_MULT_RANGING if is_ranging else DEV_MULT_TRENDING
    eff_dev_thresh = dev_thresh * dev_mult

    # Order flow
    h = highs[i]
    l = lows[i]
    if h <= l:
        ofi = 0.5
    else:
        ofi = (c - l) / (h - l)

    # Signal
    signal_side = 0
    conf = 55

    if (is_trending_bull or is_trending_bear) and abs(t) > TREND_STRENGTH_MIN:
        if abs(d) <= eff_dev_thresh * 0.3:
            if t > TREND_STRENGTH_MIN and ofi > ORDER_FLOW_MIN:
                signal_side = 1
                conf += 30
            elif t < -TREND_STRENGTH_MIN and ofi < (1.0 - ORDER_FLOW_MIN):
                signal_side = -1
                conf += 30

    if signal_side == 0:
        filtered_out['no_signal'] += 1
        continue

    signal_attempts += 1

    # BS prob
    p = probs[i]
    bs_edge = p - 0.25
    conf += int(bs_edge * 40)
    conf = min(95, conf + int(p * 20))

    # Vol regime
    if atr_pct < 0.0003:
        conf = min(95, conf + 10)
    elif atr_pct > 0.0006:
        conf = max(50, conf - 10)

    # Regime alignment
    if (is_trending_bull and signal_side == 1) or (is_trending_bear and signal_side == -1):
        conf = min(95, conf + 15)

    # Order flow bonus
    if signal_side == 1 and ofi > ORDER_FLOW_MIN:
        conf = min(95, conf + 10)
    elif signal_side == -1 and ofi < (1.0 - ORDER_FLOW_MIN):
        conf = min(95, conf + 10)

    if conf < MIN_CONFIDENCE:
        filtered_out['confidence'] += 1
        continue

    # Stop / target
    stop_dist = MIN_STOP_FRACTION * c
    if signal_side == 1:
        stop_price = c - stop_dist
        target_price = c + TP_R * stop_dist
        entry_price = c
    else:
        stop_price = c + stop_dist
        target_price = c - TP_R * stop_dist
        entry_price = c

    # Fee guard
    entry_fee_amt = entry_price * MAKER_FEE_RATE
    exit_fee_amt = entry_price * TAKER_FEE_RATE
    total_fee = entry_fee_amt + exit_fee_amt
    risk_amount = stop_dist
    if risk_amount <= 0:
        filtered_out['fee'] += 1
        continue
    fee_share = total_fee / risk_amount
    if fee_share > 0.21:
        filtered_out['fee'] += 1
        continue

    # Liquidation guard
    stop_dist_pct = stop_dist / c
    max_stop_pct = (1.0 / LEVERAGE) * 0.8
    if stop_dist_pct > max_stop_pct:
        filtered_out['liq'] += 1
        continue

    position = signal_side
    entry_candle = i
    last_signal = i

# Close open position
if position != 0:
    exit_px = closes[n-1]
    gross = (exit_px - entry_price) if position == 1 else (entry_price - exit_px)
    entry_fee = entry_price * MAKER_FEE_RATE
    exit_fee = exit_px * TAKER_FEE_RATE
    net = gross - entry_fee - exit_fee
    trades.append((entry_price, exit_px, position, net, n - 1 - entry_candle))

print(f"Total trades: {len(trades)}")
print(f"Signal attempts: {signal_attempts}")
print(f"Filtered: {filtered_out}")
if trades:
    pnls = [t[3] for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    print(f"Wins: {wins}, Losses: {len(pnls)-wins}, WR: {100*wins/len(pnls):.1f}%")
    print(f"Total PnL: {sum(pnls):.4f}")
    print(f"Profit factor: {sum(p for p in pnls if p>0)/-sum(p for p in pnls if p<0):.3f}")
else:
    print("No trades!")
