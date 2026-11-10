#!/usr/bin/env python3
"""Test: low deviation + extension + moderate BS floor."""
import os
import json
import sys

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

combos = [
    # Very low deviation, extension, moderate BS
    {"dev": 0.0002, "bs": 0.50, "stop": 0.0015, "conf": 40, "ext": 0.002},
    {"dev": 0.0002, "bs": 0.55, "stop": 0.0015, "conf": 40, "ext": 0.002},
    {"dev": 0.0002, "bs": 0.60, "stop": 0.0015, "conf": 40, "ext": 0.002},
    # Slightly higher deviation
    {"dev": 0.0005, "bs": 0.50, "stop": 0.0015, "conf": 40, "ext": 0.002},
    # Target=fv baseline for comparison
    {"dev": 0.0002, "bs": 0.55, "stop": 0.0015, "conf": 40, "ext": 0.0},
]

for c in combos:
    os.environ["AEGIS_QS_DEVIATION_ENTRY"] = str(c["dev"])
    os.environ["AEGIS_QS_BS_MIN_PROB"] = str(c["bs"])
    os.environ["AEGIS_QS_STOP_PCT"] = str(c["stop"])
    os.environ["AEGIS_QS_MIN_CONFIDENCE"] = str(c["conf"])
    os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
    os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "2"
    os.environ["AEGIS_QS_LEVERAGE"] = "100"
    os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "30"
    os.environ["AEGIS_QS_TARGET_EXTENSION"] = str(c["ext"])
    os.environ["AEGIS_QS_MR_SPEED"] = "0.20"

    strategy = XRPQuantumScalper()
    equity = 1.0
    open_trade = None
    trades = []
    signals = 0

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

        if open_trade is not None:
            px = float(candles[i]["close"])
            hit = None
            if open_trade["side"] == "BUY":
                if px <= open_trade["stop"]: hit = ("LOSS", px, "stop")
                elif px >= open_trade["target"]: hit = ("WIN", px, "target")
            else:
                if px >= open_trade["stop"]: hit = ("LOSS", px, "stop")
                elif px <= open_trade["target"]: hit = ("WIN", px, "target")

            if hit:
                rtype, px2, reason = hit
                ep = open_trade["entry"]
                lots = open_trade["lots"]
                pnl = (px2 - ep) * lots if open_trade["side"] == "BUY" else (ep - px2) * lots
                fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({"r": rtype, "pnl": pnl - fee})
                open_trade = None
                continue

        if result.get("valid") and open_trade is None:
            ep = float(candles[i]["close"])
            sp = result["structural_sl"]
            tp = result["structural_tp"]
            lots = result["lots"]
            liq_ok, _ = liquidation_guard(ep, sp, leverage=100.0, balance=equity, lots=lots)
            if not liq_ok:
                continue
            open_trade = {"side": result["side"], "entry": ep, "stop": sp, "target": tp, "lots": lots, "opened_at": i}

    if open_trade is not None:
        px = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        pnl = (px - ep) * lots if open_trade["side"] == "BUY" else (ep - px) * lots
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        equity += pnl - fee
        trades.append({"r": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee})

    wins = [t for t in trades if t["r"] == "WIN"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross = sum(t["pnl"] for t in trades)
    losses = [t for t in trades if t["r"] == "LOSS"]
    pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")
    print(f"dev={c['dev']} bs={c['bs']} stop={c['stop']} conf={c['conf']} ext={c['ext']} | "
          f"signals={signals} trades={len(trades)} WR={wr:.1f}% PF={pf:.2f} PnL=${gross:.6f} EQ=${equity:.6f}")
