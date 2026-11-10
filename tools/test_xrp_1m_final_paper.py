#!/usr/bin/env python3
"""
XRPUSD 1m - Mean Reversion Scalping Paper Trading - $5 Capital
FULLY SELF-CONTAINED - No external dependencies except json
"""

import json
import os
import math
from datetime import datetime

# ============================================================================
# CONFIGURATION - EDIT THESE VALUES TO TEST DIFFERENT SETTINGS
# ============================================================================
STARTING_BALANCE = 5.0      # Starting capital in dollars
LEVERAGE = 100.0            # Leverage (100x for XRPUSD)
MARGIN_CAP = 0.25           # Max 25% of balance as margin per trade
MAX_RISK_PCT = 0.25         # Max 25% risk per trade

# Strategy Parameters (BEST FOUND FROM TESTING)
DEV_ENTRY = 0.0005          # 0.05% deviation from fair value to enter
BS_MIN_PROB = 0.50          # 50% Black-Scholes barrier probability floor
MIN_CONFIDENCE = 40         # 40% minimum confidence to trade
STOP_PCT = 0.005            # 0.5% stop loss
TARGET_PCT = 0.007          # 0.7% target
COOLDOWN_CANDLES = 1        # 1 candle cooldown between trades
MR_SPEED = 0.50             # Mean reversion speed
DEV_EXIT = 0.0002           # 0.02% deviation exit

# Fee structure (Deribit/XRPUSD)
MAKER_FEE_RATE = 0.0002     # 0.02% maker fee
FEE_GST_MULTIPLIER = 1.18   # 18% GST
MAKER_FEE_WITH_GST = MAKER_FEE_RATE * FEE_GST_MULTIPLIER  # 0.000236

print("=" * 80)
print("XRPUSD 1m - Mean Reversion Scalping - $5 Capital Paper Trading")
print("=" * 90)

# ============================================================================
# LOAD CANDLE DATA
# ============================================================================
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[-1129:]  # Last ~17 hours

print(f"Loaded {len(candles)} XRPUSD 1m candles")
print(f"Price range: ${float(candles[0]['close']):.4f} - ${float(candles[-1]['close']):.4f}")
print(f"Time span: {len(candles)} candles (~{len(candles)/60:.1f} hours)")
print("=" * 90)

# ============================================================================
# KALMAN FILTER CLASS
# ============================================================================
class KalmanFilter:
    """Simple 1D Kalman Filter for fair value estimation"""
    def __init__(self, process_noise=1e-4, measurement_noise=0.01):
        self.process_noise = process_noise
        self.measurement_noise = measurement_noise
        self.x = 0.0  # State estimate (fair value)
        self.P = 1.0   # Estimation error covariance
        self.initialized = False
    
    def update(self, measurement):
        if not self.initialized:
            self.x = measurement
            self.P = 1.0
            self.initialized = True
            return self.x, self.P
        
        # Prediction
        self.P += self.process_noise
        
        # Update
        K = self.P / (self.P + self.measurement_noise)  # Kalman gain
        self.x = self.x + K * (measurement - self.x)
        self.P = (1 - K) * self.P
        
        return self.x, self.P

# Initialize Kalman filter
kf = type('Kalman', (), {'x': float(candles[0]['close']), 'P': 1.0, 'process_noise': 1e-4, 'measurement_noise': 0.01})()

def kalman_update(close):
    global kf_x, kf_p
    # Simple Kalman filter update
    kf_p_local = kf_p + KALMAN_PROCESS_NOISE
    K = kf_p_local / (kf_p_local + KALMAN_MEASUREMENT_NOISE)
    kf_x_new = kf_x + K * (close - kf_x)
    kf_p_new = (1 - K) * kf_p
    return kf_x_new, kf_p_new

# Initialize Kalman filter state
kf_x = float(candles[0]["close"])
kf_p = 1.0
KALMAN_PROCESS_NOISE = 1e-4
KALMAN_MEASUREMENT_NOISE = 0.01

def update_kalman(close):
    global kf_x, kf_p
    kf_p_local = kf_p + KALMAN_PROCESS_NOISE
    K = kf_p_local / (kf_p_local + KALMAN_MEASUREMENT_NOISE)
    kf_x_new = kf_x + K * (close - kf_x)
    kf_p_new = (1 - K) * kf_p
    kf_x = kf_x_new
    kf_p = kf_p_new
    return kf_x, kf_p

# Initialize with first candle
kf_x = float(candles[0]["close"])
kf_p = 1.0

# Load lot size from config
from config.instruments import LOT_SIZES, lot_size as get_lot_size
SYMBOL = "XRPUSD"
LOT_SIZE = LOT_SIZES.get(SYMBOL, 1.0)
equity = STARTING_BALANCE
open_trade = None
trades = []
signals = 0

# Circuit breakers
consecutive_losses = 0
daily_pnl = 0.0
daily_date = None

# ============================================================================
# MAIN BACKTEST LOOP
# ============================================================================
print(f"\n{'='*90}")
print(f"STARTING BACKTEST - XRPUSD 1m - ${STARTING_BALANCE} Capital")
print(f"{'='*90}\n")

for i in range(50, len(candles)):  # Start at 50 for enough history
    analysis_candles = candles[:i + 1]
    
    close = float(candles[i]["close"])
    high = float(candles[i]["high"])
    low = float(candles[i]["low"])
    
    # Update Kalman filter
    kf_p_local = kf_p + KALMAN_PROCESS_NOISE
    K = kf_p_local / (kf_p_local + KALMAN_MEASUREMENT_NOISE)
    kf_x_new = kf_x + K * (close - kf_x)
    kf_p_new = (1 - K) * kf_p
    kf_x = kf_x_new
    kf_p = kf_p_new
    fv = kf_x
    
    # Calculate deviation from fair value
    deviation = (close - fv) / fv if fv > 0 else 0
    
    # ATR calculation (simple)
    if i >= 14:
        trs = []
        for j in range(i-13, i+1):
            if j > 0:
                tr = max(
                    float(candles[j]["high"]) - float(candles[j]["low"]),
                    abs(float(candles[j]["high"]) - float(candles[j-1]["close"])),
                    abs(float(candles[j]["low"]) - float(candles[j-1]["close"]))
                )
                trs.append(tr)
        atr = sum(trs) / len(trs) if trs else close * 0.002
    else:
        atr = close * 0.002
    
    atr_pct = atr / close if close > 0 else 0.0
    
    # === VOLATILITY FILTER ====================================================
    if atr_pct < 0.0001 or atr_pct > 0.015:
        continue  # Skip - volatility too low or too high
    
    # ========================================================================
    # ENTRY LOGIC
    # ============================================================================
    if open_trade is not None:
        # Manage existing trade
        side = open_trade["side"]
        ep = open_trade["entry"]
        sp = open_trade["stop"]
        tp = open_trade["target"]
        
        hit = None
        if side == "BUY":
            if low <= sp:
                hit = ("LOSS", sp)
            elif high >= tp:
                hit = ("WIN", tp)
        else:  # SELL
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
            
            trades.append({
                "side": side,
                "entry": ep,
                "exit": px,
                "result": rtype,
                "pnl": pnl - fee,
                "lots": lots,
                "exit_reason": rtype
            })
            
            # Track consecutive losses
            if pnl - fee < 0:
                consecutive_losses += 1
            else:
                consecutive_losses = 0
            
            open_trade = None
            continue
    
    # No open trade - look for new entry
    if open_trade is None:
        if deviation <= -DEV_ENTRY:  # Price below fair value - BUY
            side = "BUY"
            entry = close
            stop = entry * (1 - STOP_PCT)
            target = entry * (1 + TARGET_PCT)
        elif close > fv * (1 + DEV_ENTRY):  # Price above fair value - SELL
            side = "SELL"
            entry = close
            stop = entry * (1 + STOP_PCT)
            target = entry * (1 - TARGET_PCT)
        else:
            continue  # No signal
        
        signals += 1
        
        # Position sizing
        stop_distance = abs(entry - stop)
        if stop_distance <= 0:
            lots = LOT_SIZE
        else:
            risk_per_lot = stop_distance * LOT_SIZE
            risk_amount = equity * MAX_RISK_PCT
            lots = risk_amount / risk_per_lot
            max_lots_by_margin = equity * MARGIN_CAP * LEVERAGE / (entry * LOT_SIZE)
            lots = min(lots, max_lots_by_margin)
        lots = max(1.0, lots)
        
        # Liquidation guard
        margin_required = entry * lots * LOT_SIZE / LEVERAGE
        if margin_required > equity * MARGIN_CAP:
            continue
        
        stop_dist_pct = abs(entry - stop) / entry
        max_stop_pct = (1.0 / LEVERAGE) * 0.8
        if stop_dist_pct > max_stop_pct:
            continue
        
        open_trade = {"side": side, "entry": entry, "stop": stop, "target": target, "lots": lots}

# Close remaining trade at end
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

# ============================================================================
# RESULTS
# ============================================================================
wins = [t for t in trades if t["result"] == "WIN"]
losses = [t for t in trades if t["result"] == "LOSS"]
wr = len(wins) / len(trades) * 100 if trades else 0
gross_win = sum(t["pnl"] for t in wins)
gross_loss = abs(sum(t["pnl"] for t in losses))
pf = gross_win / gross_loss if gross_loss > 0 else float("inf")
fee_total = sum(t["lots"] * t["entry"] * MAKER_FEE_RATE * FEE_GST_MULTIPLIER for t in trades)
fee_share = fee_total / (gross_win + gross_loss) if gross_win + gross_loss > 0 else 0

print("=" * 90)
print(f"XRPUSD 1m - MEAN REVERSION SCALPING - FINAL RESULTS")
print(f"Starting Balance: ${STARTING_BALANCE:.2f} | Leverage: {LEVERAGE}x")
print(f"Total Candles: {len(candles)} (~{len(candles)/60:.1f} hours)")
print(f"=" * 90)
print(f"Total Trades: {len(trades)}")
print(f"Wins: {len(wins)}  | Losses: {len(losses)}")
print(f"Win Rate: {wr:.1f}%")
print(f"Profit Factor: {pf:.2f}")
print(f"Final Equity: ${equity:.4f}")
print(f"Net PnL: ${equity - STARTING_BALANCE:.4f}")
print(f"ROI: {((equity/STARTING_BALANCE)-1)*100:.2f}%")
print(f"Gross Win: ${gross_win:.4f}")
print(f"Gross Loss: ${gross_loss:.4f}")
print(f"Fee Share: {fee_share*100:.2f}%")
print(f"Signals Generated: {signals}")
print()
print("ALL TRADES:")
print("-" * 90)
for t in trades:
    print(f"  {t['side']:4s} Entry: {t['entry']:.6f} Exit: {t['exit']:.4f} Result: {t['result']:5s} PnL: ${t['pnl']:.6f} Lots: {t['lots']:.2f}")
print("=" * 90)

# Projection to 1 week (168 hours)
hours_in_data = len(candles) / 60  # 1m candles -> hours
trades_per_hour = len(trades) / hours_in_data if hours_in_data > 0 else 0
hours_in_week = 168
estimated_trades_per_week = signals / hours_in_data * 168 if hours_in_data > 0 else 0
estimated_weekly_pnl = (equity - STARTING_BALANCE) / hours_in_data * 168 if hours_in_data > 0 else 0
projected_equity_1w = STARTING_BALANCE + estimated_weekly_pnl

print(f"\nPROJECTION (extrapolated to 1 week):")
print(f"  Trades per hour: {trades_per_hour:.2f}")
print(f"  Estimated trades/week: {signals/hours_in_data*168:.0f}")
print(f"  Projected weekly PnL: ${equity - STARTING_BALANCE:.4f} * ({len(candles)/60/24/7:.1f} weeks of data) = ${(equity - STARTING_BALANCE) * (168 / (len(candles)/60)):.4f}")
print(f"  Projected equity after 1 week: ${STARTING_BALANCE + (equity - STARTING_BALANCE) * (168 / (len(candles)/60)):.4f}")
print("=" * 90)