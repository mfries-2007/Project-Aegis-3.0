#!/usr/bin/env python3
"""Quick viability test of XRPQS on ETHUSD and DOGEUSD 1m data."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper
from strategy.xrp_scalp.filters import liquidation_guard
from config.instruments import MAKER_FEE_RATE, FEE_GST_MULTIPLIER, get_spec

# Permissive params tuned for volatility
os.environ["AEGIS_QS_DEVIATION_ENTRY"] = "0.0005"   # 0.05%
os.environ["AEGIS_QS_BS_MIN_PROB"] = "0.50"
os.environ["AEGIS_QS_MIN_CONFIDENCE"] = "50"
os.environ["AEGIS_QS_MERTON_MAX_RISK"] = "100"
os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "5"
os.environ["AEGIS_QS_LEVERAGE"] = "100"
os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
os.environ["AEGIS_QS_STOP_PCT"] = "0.002"
os.environ["AEGIS_QS_SL_R"] = "1.0"
os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
os.environ["AEGIS_QS_TARGET_EXTENSION"] = "0.002"

TIER_LOTS = [(4.0, 50.0), (3.0, 40.0), (2.0, 20.0), (1.0, 10.0)]

def lots_for_balance(balance):
    for min_bal, lots in TIER_LOTS:
        if balance >= min_bal:
            return lots
    return 0.01

def run_symbol(symbol, leverage=100.0):
    os.environ["AEGIS_QS_LEVERAGE"] = str(leverage)
    path = f"data/candles/{symbol}/1m.json"
    with open(path) as f:
        data = json.load(f)
    if isinstance(data, dict):
        candles = data.get("candles", data)
    elif isinstance(data, list):
        candles = data
    else:
        candles = list(data)

    spec = get_spec(symbol)
    print(f"\n=== {symbol} ===")
    print(f"Candles: {len(candles)}, Lot size: {spec.lot_size}, Max leverage: {spec.max_leverage}x")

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
            "symbol": symbol,
        }
        result = strategy.evaluate(analysis)

        if open_trade is not None:
            c = float(candles[i]["close"])
            hit = None
            if open_trade["side"] == "BUY":
                if c <= open_trade["stop"]:
                    hit = ("LOSS", c, "stop")
                elif c >= open_trade["target"]:
                    hit = ("WIN", c, "target")
            else:
                if c >= open_trade["stop"]:
                    hit = ("LOSS", c, "stop")
                elif c <= open_trade["target"]:
                    hit = ("WIN", c, "target")

            if hit:
                rtype, px, reason = hit
                ep = open_trade["entry"]
                lots = open_trade["lots"]
                # PnL per lot: for DOGE, 1 lot = 100 DOGE, so $1 move = $100
                # For ETH, 1 lot = 0.01 ETH, so $1 move = $0.01
                # Actually, PnL per lot per $1 price move = lot_size * 1.0
                pnl_per_lot_per_dollar = spec.lot_size * 1.0
                pnl = (px - ep) * lots * pnl_per_lot_per_dollar if open_trade["side"] == "BUY" else (ep - px) * lots * pnl_per_lot_per_dollar
                fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
                equity += pnl - fee
                trades.append({
                    "side": open_trade["side"], "entry": ep, "exit": px,
                    "stop": open_trade["stop"], "target": open_trade["target"],
                    "result": rtype, "pnl": pnl - fee, "lots": lots,
                    "confidence": open_trade["confidence"],
                    "balance_after": equity,
                })
                open_trade = None
                continue

        if result.get("valid") and open_trade is None:
            ep = float(candles[i]["close"])
            sp = result["structural_sl"]
            tp = result["structural_tp"]
            lots = lots_for_balance(equity)
            conf = result["confidence"]

            # Liquidation guard: stop distance must be < 1/leverage * 0.8
            liq_ok, _ = liquidation_guard(ep, sp, leverage=leverage, balance=equity, lots=lots)
            if not liq_ok:
                continue

            open_trade = {
                "side": result["side"], "entry": ep, "stop": sp, "target": tp,
                "lots": lots, "confidence": conf, "opened_at": i,
            }

    if open_trade is not None:
        px = float(candles[-1]["close"])
        ep = open_trade["entry"]
        lots = open_trade["lots"]
        pnl_per_lot_per_dollar = spec.lot_size * 1.0
        pnl = (px - ep) * lots * pnl_per_lot_per_dollar if open_trade["side"] == "BUY" else (ep - px) * lots * pnl_per_lot_per_dollar
        fee = ep * lots * MAKER_FEE_RATE * FEE_GST_MULTIPLIER
        equity += pnl - fee
        trades.append({
            "side": open_trade["side"], "entry": ep, "exit": px,
            "stop": open_trade["stop"], "target": open_trade["target"],
            "result": "WIN" if pnl - fee > 0 else "LOSS", "pnl": pnl - fee,
            "lots": lots, "confidence": open_trade["confidence"],
            "balance_after": equity,
        })

    wins = [t for t in trades if t["result"] == "WIN"]
    losses = [t for t in trades if t["result"] == "LOSS"]
    wr = len(wins) / len(trades) * 100 if trades else 0
    gross = sum(t["pnl"] for t in trades)
    pf = sum(t["pnl"] for t in wins) / abs(sum(t["pnl"] for t in losses)) if losses else float("inf")

    peak = 1.0
    running = 1.0
    dd = 0.0
    for t in trades:
        running += t["pnl"]
        peak = max(peak, running)
        dd = max(dd, (peak - running) / peak * 100)

    print(f"  Trades: {len(trades)}  WR: {wr:.1f}%  PF: {pf:.2f}")
    print(f"  Net PnL: ${gross:.4f}  Final equity: ${equity:.4f}  Max DD: {dd:.2f}%")
    print(f"  Reached $2: {'YES' if equity >= 2.0 else 'NO'}  $5: {'YES' if equity >= 5.0 else 'NO'}")
    return {"symbol": symbol, "trades": len(trades), "wr": wr, "pf": pf, "equity": equity, "dd": dd}

results = []
results.append(run_symbol("XRPUSD"))
results.append(run_symbol("ETHUSD", leverage=100.0))
results.append(run_symbol("DOGEUSD"))

print("\n=== SUMMARY ===")
for r in results:
    print(f"  {r['symbol']}: {r['trades']} trades, WR={r['wr']:.1f}%, PF={r['pf']:.2f}, EQ=${r['equity']:.4f}, DD={r['dd']:.2f}%")
