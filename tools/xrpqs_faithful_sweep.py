#!/usr/bin/env python3
"""
Faithful XRP Quantum Scalper backtest + parameter sweep.

Runs the REAL XRPQuantumScalper.evaluate() candle by candle with
env-overridable parameters, captures entries and the strategy's own
stop/target/time-stop exits, and reports trades / win rate / avg R.
Grid-sweeps dev_entry, bs_min_prob, mert_max_risk, min_confidence to
answer whether the 75% win-rate target is achievable.

Usage:
    python tools/xrpqs_faithful_sweep.py
"""
from __future__ import annotations

import json
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CANDLE_PATH = os.path.join(ROOT, "data", "candles", "XRPUSD", "1m.json")


def load_candles(path):
    with open(path) as f:
        return json.load(f)


def set_env(p):
    os.environ["AEGIS_QS_DEVIATION_ENTRY"] = str(p["dev_entry"])
    os.environ["AEGIS_QS_BS_MIN_PROB"] = str(p["bs_min"])
    os.environ["AEGIS_QS_MERTON_MAX_RISK"] = str(p["mert_max"])
    os.environ["AEGIS_QS_MIN_CONFIDENCE"] = str(p["min_conf"])
    # geometry & others fixed at defaults
    os.environ["AEGIS_QS_STOP_PCT"] = "0.003"
    os.environ["AEGIS_QS_SL_R"] = "1.0"
    os.environ["AEGIS_QS_LEVERAGE"] = "100.0"
    os.environ["AEGIS_QS_MAX_HOLD_MINUTES"] = "60"
    os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "60"
    os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "5"
    os.environ["AEGIS_QS_MAKER_FEE_RATE"] = "0.0002"
    # clear cached module-level constants by reimporting is hard; instead the
    # strategy reads env at import time. We force a fresh module each run.


def run_backtest(candles, p):
    # Force re-read of env by reimporting the strategy module.
    import importlib
    import strategy.xrp_scalp.xrp_quantum_scalp as mod
    importlib.reload(mod)
    # Re-read env now that it's set (module-level _env_float reads at import;
    # reload re-runs them). Re-import the class.
    Scalper = mod.XRPQuantumScalper
    s = Scalper()
    trades = []  # each: {side, entry, stop, target, conf, bs_prob, dev, jr, outcome, R}
    open_trade = None
    n = len(candles)
    for i in range(n):
        analysis = {"candles": candles[: i + 1], "indicators": {}, "regime": "", "balance": 1.0}
        res = s.evaluate(analysis)
        if res.get("exit_reason") is not None and open_trade is not None:
            entry = open_trade["entry"]; side = open_trade["side"]
            stop = open_trade["stop"]; target = open_trade["target"]
            risk_distance = abs(entry - stop)
            exit_price = float(res.get("exit_price", candles[i]["close"]))
            if side == "BUY":
                R = (exit_price - entry) / risk_distance
            else:
                R = (entry - exit_price) / risk_distance
            reason = res["exit_reason"]
            win = (reason == "target") or (reason == "time_stop" and R > 0)
            loss = (reason == "stop") or (reason == "time_stop" and R < 0)
            trades.append({**open_trade, "outcome": "win" if win else ("loss" if loss else "flat"),
                           "R": R, "exit_reason": reason,
                           "exit_candle": i})
            open_trade = None
            continue
        if res.get("valid"):
            open_trade = {"side": res["side"], "entry": float(candles[i]["close"]),
                          "stop": float(res["structural_sl"]), "target": float(res["structural_tp"]),
                          "conf": int(res["confidence"]), "bs_prob": float(res.get("bs_probability", 0.0)),
                          "dev": float(res.get("kalman_deviation", 0.0)),
                          "jr": float(res.get("merton_jump_risk", 0.0)),
                          "opened_at": i}
    # close any still-open trade at last price (flat, exclude from WR)
    return trades


def summarize(trades, label):
    completed = [t for t in trades if t["outcome"] in ("win", "loss")]
    n = len(completed)
    if n == 0:
        print(f"  {label}: 0 completed trades")
        return 0.0, 0
    wins = [t for t in completed if t["outcome"] == "win"]
    losses = [t for t in completed if t["outcome"] == "loss"]
    wr = len(wins) / n * 100.0
    awr = sum(t["R"] for t in wins) / len(wins) if wins else 0.0
    alr = sum(-t["R"] for t in losses) / len(losses) if losses else 0.0
    avgR = sum(t["R"] for t in completed) / n
    print(f"  {label}: trades={n} wins={len(wins)} losses={len(losses)} "
          f"WR={wr:.2f}% avgWinR={awr:+.3f} avgLossR={-alr:+.3f} avgR={avgR:+.3f}")
    return wr, n


def main():
    candles = load_candles(CANDLE_PATH)
    print(f"Candles: {len(candles)}")

    base = {"dev_entry": 0.002, "bs_min": 0.70, "mert_max": 40.0, "min_conf": 65}
    print("\n== Current parameters ==")
    set_env(base)
    res = run_backtest(candles, base)
    summarize(res, "current")

    print("\n== Parameter sweep (WR / trades / avgR) ==")
    print(f"  {'dev_entry':<10} {'bs_min':<8} {'mert_max':<9} {'min_conf':<9} "
          f"{'trades':>7} {'WR':>7} {'avgR':>7}")
    best = None
    for dev in [0.0005, 0.001, 0.0015, 0.002]:
        for bs in [0.55, 0.60, 0.65, 0.70]:
            for mert in [40.0, 55.0, 70.0, 90.0]:
                for conf in [50, 65]:
                    p = {"dev_entry": dev, "bs_min": bs, "mert_max": mert, "min_conf": conf}
                    set_env(p)
                    res = run_backtest(candles, p)
                    wr, nt = summarize(res, "")
                    if wr is None or nt == 0:
                        continue
                    if best is None or (wr, nt) > (best[0], best[1]):
                        best = (wr, nt, p)
    if best:
        wr, nt, p = best
        print(f"\nBEST (max WR, then trades): dev_entry={p['dev_entry']*100:.2f}%  "
              f"bs_min={p['bs_min']}  mert_max={p['mert_max']}  min_conf={p['min_conf']}  "
              f"-> WR={wr:.2f}% trades={nt}")
    print("\nNOTE: exits use the strategy's own stop/target/time-stop logic.")


if __name__ == "__main__":
    main()
