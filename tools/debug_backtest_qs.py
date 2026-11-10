#!/usr/bin/env python3
"""Debug backtest: check why trades are skipped."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.002"
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.70"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "65"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "5"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
os.environ["AEGIS_QS_STOP_PCT"] = "0.003"

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER

CANDLE_PATH = "data/candles/XRPUSD/1m.json"
STARTING_BALANCE = 1.0

with open(CANDLE_PATH) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data.get("data", list(data.values())[0] if data else []))
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

strategy = XRPQuantumScalper()
equity = STARTING_BALANCE
signals = 0
skipped_liq = 0
trades = []

for i in range(len(candles)):
    analysis = {
        "candles": candles[:i + 1],
        "indicators": {},
        "regime": "RANGING",
        "balance": equity,
        "symbol": "XRPUSD",
    }
    result = strategy.evaluate(analysis)

    if result.get("valid"):
        signals += 1
        side = result["side"]
        entry = float(candles[i]["close"])
        stop = result["structural_sl"]
        target = result["structural_tp"]
        lots = result["lots"]
        conf = result["confidence"]

        # Check liquidation guard
        liq_ok, liq_reason = liquidation_guard(
            entry, stop, leverage=100.0, balance=equity, lots=lots)
        
        if signals <= 5 or not liq_ok:
            print(f"Candle {i}: {side} entry={entry:.4f} stop={stop:.4f} lots={lots:.4f} "
                  f"conf={conf} liq_ok={liq_ok} ({liq_reason})")
            if not liq_ok:
                skipped_liq += 1
        
        if liq_ok:
            # Simulate trade
            c = float(candles[min(i + 1, len(candles) - 1)]["close"])
            if side == "BUY":
                if c >= target:
                    pnl = (target - entry) * lots
                    result_type = "WIN"
                elif c <= stop:
                    pnl = (stop - entry) * lots
                    result_type = "LOSS"
                else:
                    continue  # still open
            else:
                if c <= target:
                    pnl = (entry - target) * lots
                    result_type = "WIN"
                elif c >= stop:
                    pnl = (entry - stop) * lots
                    result_type = "LOSS"
                else:
                    continue
            
            entry_fee = entry * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            net_pnl = pnl - entry_fee
            equity += net_pnl
            trades.append({"side": side, "result": result_type, "pnl": net_pnl})
            print(f"  -> {result_type} pnl=${net_pnl:.6f} equity=${equity:.6f}")

print(f"\nSignals: {signals}, Skipped by liq guard: {skipped_liq}")
print(f"Trades: {len(trades)}")
if trades:
    wins = [t for t in trades if t["result"] == "WIN"]
    wr = len(wins) / len(trades) * 100
    print(f"Win rate: {wr:.1f}%")
    print(f"Final equity: ${equity:.6f}")
