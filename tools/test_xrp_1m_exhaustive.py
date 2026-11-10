#!/usr/bin/env python3
"""
XRPUSD 1m — Exhaustive parameter sweep — $10 Capital
Test EVERY reasonable target/stop combination for ANY profitability
"""
import os
import json
import sys
import importlib

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

STARTING_BALANCE = 10.0
LEVERAGE = 100.0
MARGIN_CAP = 0.25
MAX_RISK_PCT = 0.25  # Higher risk per trade

def size_position(balance, entry, stop, lot_size):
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

def run_symbol(symbol, timeframe, max_candles, params):
    path = f"data/candles/{symbol}/{timeframe}.json"
    with open(path) as f:
        data = json.load(f)
    if isinstance(data, dict):
        candles = data.get("candles", data)
    elif isinstance(data, list):
        candles = data
    else:
        candles = list(data)
    candles = candles[-max_candles:]

    spec = get_spec(symbol)
    lot_size = spec.lot_size

    import strategy.xrp_scalp.xrp_trend_scalper as ts_mod
    for k, v in params.items():
        os.environ[k] = str(v)
    importlib.reload(ts_mod)
    from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper as TS

    strategy = TS()
    equity = STARTING_BALANCE
    open_trade = None
    trades = []
    signals = 0
    fee_total = 0.0

    for i in range(len(candles)):
        analysis = {
            "candles": candles[:i + 1],
            "indicators": {},
            "regime": "RANGING",
            "balance": equity,
            "symbol": symbol,
        }
        result = strategy.evaluate(analysis)

        exit_reason = result.get("exit_reason")
        if exit_reason and open_trade is not None:
            ep = open_trade["entry"]
            lots = open_trade["lots"]
            side = open_trade["side"]
            c = float(candles[i]["close"])
            pnl_per_lot = lot_size * 1.0
            pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
            fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
            fee_total += fee
            equity += pnl - fee
            trades.append({
                "side": side, "entry": ep, "exit": c,
                "result": "WIN" if pnl - fee > 0 else "LOSS",
                "pnl": pnl - fee, "lots": lots,
            })
            open_trade = None
            continue

        if not result.get("valid"):
            continue

        signals += 1
        ep = float(candles[i]["close"])
        sp = result["structural_sl"]
        tp = result["structural_tp"]
        lots = size_position(equity, ep, sp, lot_size)
        liq_ok, _ = liquidation_guard(ep, sp, leverage=LEVERAGE, balance=equity, lots=lots, lot_size=lot_size)
        if not liq_ok:
            continue
        open_trade = {"side": result["side"], "entry": ep, "stop": sp, "target": tp, "lots": lots}

    if open_trade is not None:
        c = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        side = open_trade["side"]
        pnl_per_lot = lot_size * 1.0
        pnl = (c - ep) * lots * pnl_per_lot if side == "BUY" else (ep - c) * lots * pnl_per_lot
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        fee_total += fee
        equity += pnl - fee
        trades.append({
            "side": side, "entry": ep, "exit": c,
            "result": "WIN" if pnl - fee > 0 else "LOSS",
            "pnl": pnl - fee, "lots": lots,
            "exit_reason": "end_of_data",
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross_win = sum(t["pnl"] for t in wins)
    gross_loss = abs(sum(t["pnl"] for t in losses))
    pf = gross_win / gross_loss if gross_loss > 0 else float("inf")
    total_move = gross_win + gross_loss
    fee_share = fee_total / total_move if total_move > 0 else 0
    return {"symbol": symbol, "timeframe": timeframe, "trades": len(trades),
            "wr": wr, "pf": pf, "equity": equity, "pnl": equity - STARTING_BALANCE,
            "fee_share": fee_share * 100, "signals": signals}

# Test XRPUSD 1m with MANY parameter combinations
targets = [0.001, 0.0015, 0.002, 0.003, 0.004, 0.005, 0.008, 0.01]
stops = [0.001, 0.002, 0.003, 0.005, 0.008]

print("=" * 100)
print("XRPUSD 1m — EXHAUSTIVE PARAMETER SWEEP — $10 Capital")
print("Target: ANY profitable combination (EQ > $10)")
print("=" * 100)

results = []
for target in targets:
    for stop in stops:
        if target <= stop:
            continue  # Target must be larger than stop
        params = {
            "QS_DEVIATION_ENTRY": "0.0005",
            "QS_BS_MIN_PROB": "0.40",
            "QS_MIN_CONFIDENCE": "35",
            "QS_MERTON_MAX_RISK": "100",
            "QS_COOLDOWN_CANDLES": "1",
            "QS_LEVERAGE": "100",
            "QS_MAX_RISK_PER_TRADE": "0.25",
            "QS_MIN_DATA_CANDLES": "60",
            "QS_STOP_PCT": stop,
            "QS_SL_R": "1.0",
            "QS_MR_SPEED": "0.50",
            "QS_TARGET_EXTENSION": target,
            "QS_MAX_CONSECUTIVE_LOSS": "15",
            "QS_MAX_DAILY_LOSS_PCT": "0.40",
            "QS_KALMAN_PROCESS_NOISE": "1e-4",
            "QS_KALMAN_MEASUREMENT_NOISE": "0.01",
        }
        r = run_symbol("XRPUSD", "1m", 1129, params)
        results.append((target, stop, r))
        meets_15 = r["equity"] >= 15.0
        meets_wr = r["wr"] >= 80.0
        meets_fee = r["fee_share"] <= 12.0
        print(f"  T={target*100:.2f}% S={stop*100:.2f}%: {r['trades']:3d} trades, "
              f"WR={r['wr']:6.1f}%, PF={r['pf']:6.2f}, EQ=${r['equity']:8.4f}, "
              f"PnL=${r['pnl']:8.4f}, Signals={r['signals']:5d}, "
              f"$15={'Y' if meets_15 else 'N'} 80%WR={'Y' if meets_wr else 'N'} Fee={'Y' if meets_fee else 'N'}")

print("\n" + "=" * 100)
print("BEST EQUITY (top 10)")
print("=" * 100)
results.sort(key=lambda x: -x[2]["equity"])
for target, stop, r in results[:10]:
    print(f"  T={target*100:.2f}% S={stop*100:.2f}%: {r['trades']:3d} trades, "
          f"WR={r['wr']:6.1f}%, PF={r['pf']:6.2f}, EQ=${r['equity']:8.4f}, "
          f"PnL=${r['pnl']:8.4f}")

print("\n" + "=" * 100)
print("PROFITABLE COMBINATIONS (EQ > $10)")
print("=" * 100)
profitable = [r for r in results if r[2]["equity"] > 10.0]
print(f"  {len(profitable)} out of {len(results)} combinations are profitable")
for target, stop, r in profitable[:10]:
    print(f"  T={target*100:.2f}% S={stop*100:.2f}%: {r['trades']:3d} trades, "
          f"WR={r['wr']:6.1f}%, PF={r['pf']:6.2f}, EQ=${r['equity']:8.4f}, "
          f"PnL=${r['pnl']:8.4f}")
