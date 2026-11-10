import json
import sys
import os

# Load candle data
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[-1129:]

STARTING_BALANCE = 5.0
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.25

# Kalman filter
fv = float(candles[0]["close"])
kf_p = 1.0
process_noise = 1e-4
measurement_noise = 0.01

def kalman_update(fv, kf_p, close):
    kf_p += process_noise
    k = kf_p / (kf_p + measurement_noise)
    fv = fv + k * (close - fv)
    kf_p = (1 - k) * kf_p
    return fv, kf_p

def size_position(balance, entry, stop, lot_size=1.0):
    stop_distance = abs(entry - stop)
    if stop_distance <= 0:
        return lot_size
    risk_per_lot = stop_distance * lot_size
    risk_amount = balance * MAX_RISK_PCT
    lots = risk_amount / risk_per_lot
    max_lots_by_margin = balance * MARGIN_CAP * LEVERAGE / (entry * lot_size)
    lots = min(lots, max_lots_by_margin)
    lots = max(1.0, lots)
    return lots

equity = STARTING_BALANCE
open_trade = None
trades = []
signals = 0

for i in range(1, len(candles)):
    prev_close = float(candles[i-1]["close"])
    close = float(candles[i]["close"])
    high = float(candles[i]["high"])
    low = float(candles[i]["low"])
    
    # Kalman update
    kf_p += process_noise
    k = kf_p / (kf_p + measurement_noise)
    fv = fv + k * (close - fv)
    kf_p = (1 - k) * kf_p
    
    # Manage open trade
    if open_trade is not None:
        side = open_trade["side"]
        ep = open_trade["entry"]
        sp = open_trade["stop"]
        tp = open_trade["target"]
        lots = open_trade["lots"]
        
        hit = None
        if side == "BUY":
            if low <= sp:
                hit = ("LOSS", sp)
            elif high >= tp:
                hit = ("WIN", tp)
        else:
            if high >= sp:
                hit = ("LOSS", sp)
            elif low <= tp:
                hit = ("WIN", tp)
        
        if hit:
            rtype, px = hit
            pnl_per_lot = LOT_SIZE * 1.0
            pnl = (px - ep) * lots * pnl_per_lot if side == "BUY" else (ep - px) * lots * pnl_per_lot
            fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            equity += pnl - fee
            trades.append({"side": side, "entry": ep, "exit": px, "result": rtype, "pnl": pnl - fee, "lots": lots})
            open_trade = None
            continue
    
    if open_trade is None:
        deviation = (close - fv) / fv if fv > 0 else 0
        
        if close > prev_close:
            side = "BUY"
            entry = close
            stop = entry * (1 - 0.005)
            target = entry * (1 + 0.007)
        elif close < prev_close:
            side = "SELL"
            entry = close
            stop = entry * (1 + 0.005)
            target = entry * (1 - 0.007)
        else:
            continue
        
        signals += 1
        lots = size_position(equity, entry, stop, LOT_SIZE)
        margin_required = entry * lots * LOT_SIZE / LEVERAGE
        if margin_required > equity * MARGIN_CAP:
            continue
        stop_dist_pct = abs(entry - stop) / entry
        max_stop_pct = (1.0 / LEVERAGE) * 0.8
        if stop_dist_pct > max_stop_pct:
            continue
        
        open_trade = {"side": side, "entry": ep, "stop": stop, "target": tp, "lots": lots}

if open_trade is not None:
    c = float(candles[-1]["close"])
    ep = open_trade["entry"]
    lots = open_trade["lots"]
    side = open_trade["side"]
    pnl_per_lot = LOT_SIZE * 1.0
    pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
    fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
    equity += pnl - fee
    trades.append({
        "side": side, "entry": ep, "exit": c,
        "result": "WIN" if pnl - fee > 0 else "LOSS",
        "pnl": pnl - fee, "lots": lots,
    })

wins = [t for t in trades if t["result"] == "WIN"]
losses = [t for t in trades if t["result"] == "LOSS"]
wr = len(wins) / len(trades) * 100 if trades else 0
gross_win = sum(t["pnl"] for t in wins)
gross_loss = abs(sum(t["pnl"] for t in losses))
pf = gross_win / gross_loss if gross_loss > 0 else float("inf")

print(f"Total trades: {len(trades)}")
print(f"Wins: {len(wins)}")
print(f"Losses: {len(losses)}")
print(f"Win Rate: {wr:.2f}%")
print(f"Profit Factor: {pf:.2f}")
print(f"Final Equity: ${equity:.4f}")
print(f"Net PnL: ${equity - STARTING_BALANCE:.4f}")
print(f"ROI: {((equity/STARTING_BALANCE)-1)*100:.2f}%")
print()
print("Trade Details:")
for t in trades:
    print(f"  {t['side']:4s} {t['entry']:.4f} -> {t['exit']:.4f} {t['result']:5s} pnl=${t['pnl']:.6f} lots={t['lots']:.2f}")
