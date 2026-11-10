#!/usr/bin/env python3
"""
XRPUSD 1m - XRPTrendScalper Paper Trading - $5 Capital
Using actual strategy implementation
"""
import json
import os
from datetime import datetime

# Set environment for strategy
os.environ["AEGIS_TS_LEVERAGE"] = "100.0"
os.environ["AEGIS_TS_MARGIN_CAP"] = "0.25"
os.environ["AEGIS_TS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_TS_MIN_CONFIDENCE"] = "55"
os.environ["AEGIS_TS_DEVIATION_ENTRY"] = "0.0005"
os.environ["AEGIS_TS_BS_MIN_PROB"] = "0.55"
os.environ["AEGIS_TS_STOP_PCT"] = "0.0015"
os.environ["AEGIS_TS_TREND_EXTENSION"] = "0.003"
os.environ["AEGIS_TS_COOLDOWN_CANDLES"] = "5"
os.environ["AEGIS_TS_MAKER_FEE_RATE"] = "0.0002"

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper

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

print("=" * 90)
print("XRPUSD 1m - XRPTrendScalper - $5 Capital Paper Trading (ACTUAL STRATEGY)")
print(f"Loaded {len(candles)} candles (~{len(candles)/60:.1f} hours)")
print(f"Price range: ${float(candles[0]['close']):.4f} - ${float(candles[-1]['close']):.4f}")
print("=" * 90)

# Create strategy instance
strategy = XRPTrendScalper()
STARTING_BALANCE = 5.0
equity = STARTING_BALANCE
trades = []
open_trade = None

# Simulate
for i in range(60, len(candles)):  # Need enough history
    window_candles = candles[max(0, i-200):i+1]  # Lookback window
    analysis = {
        "candles": window_candles,
        "indicators": {},
        "regime": "TREND",
        "balance": equity,
        "symbol": "XRPUSD"
    }
    
    result = strategy.evaluate(analysis)
    
    if not result.get("valid", False):
        continue
    
    if open_trade is None and result.get("side") in ["BUY", "SELL"]:
        side = result["side"]
        entry = result["entry_price"] or float(candles[i]["close"])
        stop = result["stop_loss"]
        target = result["take_profit"]
        confidence = result.get("confidence", 0)
        
        # Check if we can afford
        stop_dist = abs(entry - stop)
        risk_amount = equity * 0.10  # 10% risk
        lot_size_contract = 1.0  # XRPUSD lot size
        risk_per_lot = stop_dist * lot_size_contract
        if risk_per_lot <= 0:
            continue
        lots = risk_amount / risk_per_lot
        margin_req = entry * lots * lot_size_contract / 100.0
        if margin_req > equity * 0.25:
            continue
        if lots < 0.01:
            continue
        if lots > 100:
            lots = 100
        
        open_trade = {
            "side": side,
            "entry": entry,
            "stop": stop,
            "target": target,
            "lots": lots,
            "confidence": confidence
        }
        strategy.last_signal_candle = i
        continue
    
    # Check exit
    if open_trade is not None:
        side = open_trade["side"]
        ep = open_trade["entry"]
        sp = open_trade["stop"]
        tp = open_trade["target"]
        lots = open_trade["lots"]
        high = float(candles[i]["high"])
        low = float(candles[i]["low"])
        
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
            lot_size_contract = 1.0
            pnl_per_lot = lot_size_contract
            pnl = (px - ep) * lots * pnl_per_lot if side == "BUY" else (ep - px) * lots * pnl_per_lot
            maker_fee = ep * lots * lot_size_contract * 0.0002 * 1.18
            equity += pnl - maker_fee
            trades.append({
                "side": side,
                "entry": ep,
                "exit": px,
                "result": rtype,
                "pnl": pnl - maker_fee,
                "lots": lots,
                "confidence": open_trade["confidence"]
            })
            open_trade = None
            # Update strategy state
            strategy._open_trade = None
            if pnl - maker_fee < 0:
                strategy._consecutive_losses += 1
            else:
                strategy._consecutive_losses = 0
            continue

# Close any remaining
if open_trade is not None:
    c = float(candles[-1]["close"])
    ep = open_trade["entry"]
    lots = open_trade["lots"]
    side = open_trade["side"]
    lot_size_contract = 1.0
    pnl = (c - ep) * lots * lot_size_contract if side == "BUY" else (ep - c) * lots * lot_size_contract
    maker_fee = ep * lots * lot_size_contract * 0.0002 * 1.18
    equity += pnl - maker_fee
    trades.append({
        "side": side, "entry": ep, "exit": c,
        "result": "WIN" if pnl - maker_fee > 0 else "LOSS",
        "pnl": pnl - maker_fee, "lots": lots
    })

# Results
wins = [t for t in trades if t["result"] == "WIN"]
losses = [t for t in trades if t["result"] == "LOSS"]
wr = len(wins)/len(trades)*100 if trades else 0
gross_win = sum(t["pnl"] for t in wins)
gross_loss = abs(sum(t["pnl"] for t in losses))
pf = gross_win/gross_loss if gross_loss > 0 else float('inf')

print("\n" + "="*90)
print(f"XRPUSD 1m - XRPTrendScalper RESULTS - Starting: $5.00 | Final: ${equity:.4f}")
print("="*90)
print(f"Total Trades: {len(trades)} | Wins: {len(wins)} | Losses: {len(losses)}")
print(f"Win Rate: {wr:.1f}% | Profit Factor: {pf:.2f}")
print(f"Net PnL: ${equity - STARTING_BALANCE:.4f} | ROI: {((equity/STARTING_BALANCE)-1)*100:.2f}%")
print(f"Gross Win: ${gross_win:.4f} | Gross Loss: ${gross_loss:.4f}")
if trades:
    fee_total = sum(t['entry']*t['lots']*1.0*0.0002*1.18 for t in trades)
    print(f"Total Fees: ${fee_total:.4f}")
print("="*90)
for t in trades[:20]:  # Show first 20
    conf = t.get('confidence','N/A')
    print(f"  {t['side']:4s} E:{t['entry']:.5f} X:{t['exit']:.5f} {t['result']:4s} PnL:${t['pnl']:.4f} L:{t['lots']:.2f} C:{conf}")
if len(trades) > 20:
    print(f"  ... and {len(trades)-20} more trades")
print("="*90)
