#!/usr/bin/env python3
"""
Focused parameter test for XRPQuantumScalper.
Tests deviation entry and BS prob combinations, measuring WR, trade count, PnL.
"""
import os
import json
import sys
import itertools

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER

CANDLE_PATH = "data/candles/XRPUSD/1m.json"

with open(CANDLE_PATH) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data.get("data", list(data.values())[0] if data else []))
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

print(f"Loaded {len(candles)} candles")

# Parameter grid
deviation_entries = [0.0002, 0.0005, 0.001, 0.002]
bs_probs = [0.55, 0.60, 0.65, 0.70]
stop_pcts = [0.001, 0.0015, 0.002]
min_confs = [50, 60, 65]

results = []

for dev, bs, stop, conf in itertools.product(deviation_entries, bs_probs, stop_pcts, min_confs):
    os.environ["AEGIS_QS_DEVIATION_ENTRY"] = str(dev)
    os.environ["AEGIS_QS_BS_MIN_PROB"] = str(bs)
    os.environ["AEGIS_QS_STOP_PCT"] = str(stop)
    os.environ["AEGIS_QS_MIN_CONFIDENCE"] = str(conf)
    os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
    os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "3"
    os.environ["AEGIS_QS_LEVERAGE"] = "100"
    os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "30"
    os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"
    os.environ["AEGIS_QS_MR_SPEED"] = "0.20"

    strategy = XRPQuantumScalper()
    equity = 1.0
    open_trade = None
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

        # Manage open trade
        if open_trade is not None:
            c = float(candles[i]["close"])
            exit_hit = None
            if open_trade["side"] == "BUY":
                if c <= open_trade["stop"]:
                    exit_hit = ("LOSS", c, "stop")
                elif c >= open_trade["target"]:
                    exit_hit = ("WIN", c, "target")
            else:
                if c >= open_trade["stop"]:
                    exit_hit = ("LOSS", c, "stop")
                elif c <= open_trade["target"]:
                    exit_hit = ("WIN", c, "target")

            if exit_hit:
                rtype, exit_price, reason = exit_hit
                entry_p = open_trade["entry"]
                lots = open_trade["lots"]
                if open_trade["side"] == "BUY":
                    pnl = (exit_price - entry_p) * lots
                else:
                    pnl = (entry_p - exit_price) * lots
                entry_fee = entry_p * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                net_pnl = pnl - entry_fee
                equity += net_pnl
                trades.append({"side": open_trade["side"], "result": rtype, "pnl": net_pnl})
                open_trade = None
                continue

        # New entry
        if result.get("valid") and open_trade is None:
            entry_p = float(candles[i]["close"])
            stop_p = result["structural_sl"]
            target_p = result["structural_tp"]
            lots = result["lots"]

            liq_ok, _ = liquidation_guard(
                entry_p, stop_p, leverage=100.0, balance=equity, lots=lots)
            if not liq_ok:
                continue

            open_trade = {
                "side": result["side"], "entry": entry_p, "stop": stop_p,
                "target": target_p, "lots": lots, "opened_at": i,
            }

    # Close remaining
    if open_trade is not None:
        c = float(candles[-1]["close"])
        entry_p = open_trade["entry"]
        lots = open_trade["lots"]
        if open_trade["side"] == "BUY":
            pnl = (c - entry_p) * lots
        else:
            pnl = (entry_p - c) * lots
        entry_fee = entry_p * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        net_pnl = pnl - entry_fee
        equity += net_pnl
        trades.append({"side": open_trade["side"], "result": "WIN" if net_pnl > 0 else "LOSS", "pnl": net_pnl})

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross = sum(t["pnl"] for t in trades)
    pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")
    dd = 0.0
    peak = 1.0
    running = 1.0
    for t in trades:
        running += t["pnl"]
        peak = max(peak, running)
        dd = max(dd, (peak - running) / peak * 100)

    results.append({
        "dev": dev, "bs": bs, "stop": stop, "conf": conf,
        "trades": len(trades), "wr": wr, "pf": pf,
        "pnl": gross, "eq": equity, "dd": dd,
    })

# Sort by win rate desc, then by PnL desc
results.sort(key=lambda r: (-r["wr"], -r["pnl"]))

print(f"\n{'Dev':>6} {'BS':>5} {'Stop':>6} {'Conf':>5} {'Trades':>7} {'WR%':>6} {'PF':>6} {'PnL':>10} {'Eq':>10} {'DD%':>6}")
for r in results[:20]:
    print(f"{r['dev']:>6} {r['bs']:>5} {r['stop']:>6} {r['conf']:>5} {r['trades']:>7} {r['wr']:>6.1f} {r['pf']:>6.2f} {r['pnl']:>10.6f} {r['eq']:>10.6f} {r['dd']:>6.2f}")

print(f"\nTotal combinations tested: {len(results)}")
print(f"Combinations with trades > 0: {sum(1 for r in results if r['trades'] > 0)}")
print(f"Combinations with WR >= 75%: {sum(1 for r in results if r['wr'] >= 75 and r['trades'] > 0)}")
print(f"Combinations with PF >= 1.5: {sum(1 for r in results if r['pf'] >= 1.5 and r['trades'] > 0)}")
print(f"Combinations with equity >= $5: {sum(1 for r in results if r['eq'] >= 5.0 and r['trades'] > 0)}")

# Best overall (WR >= 75% and trades > 0)
viable = [r for r in results if r["wr"] >= 75 and r["trades"] > 0]
if viable:
    best = viable[0]
    print(f"\nBest viable (WR>=75%): dev={best['dev']} bs={best['bs']} stop={best['stop']} conf={best['conf']}")
    print(f"  Trades={best['trades']} WR={best['wr']:.1f}% PF={best['pf']:.2f} PnL=${best['pnl']:.6f} EQ=${best['eq']:.6f}")
else:
    print("\nNo combination achieved WR >= 75% with trades > 0")
