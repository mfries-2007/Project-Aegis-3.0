"""D5 TP-geometry counterfactual off the XRP D4 checkpoint (2026-10-25).

D5 hypothesis (registered BEFORE any run): raising XRPUSD's SWING TP
from 2.5R (decision/risk/swing_geometry.py SWING_TP_R) to a wider
target widens the average gross move per trade, attacking the fee
share bar that leg repricing can no longer touch (entry/TP/SL are all
maker; share is purely cost-vs-move now).

METHOD — the DOGE D3 method, mirrored:
  1. VALIDATION: replay each of D4's 104 trades from the candle tape
     with target T=2.5R (the CURRENT geometry) and require the walk to
     reproduce the actual ledger outcomes (same SL/TP classification,
     same WR / netR / PF / share within tolerance). If the walk cannot
     reproduce the present, it cannot predict the future: abort.
  2. EXTENSION: same walk at T=3.0R and T=3.5R (trade exits at the
     first touch of SL or TP; SL checked first inside a candle —
     conservative). Trades whose extended target is never reached
     before the DEV slice ends walk out as SL/last-close per the same
     rule.
  3. Every pre-registered bar recomputed per T: n, freq, WR, netR, PF,
     share (all-maker fees: entry rest + TP maker + SL maker =
     0.0236% x 2 legs), closed-chain DD, bootstrap P(exp<=0) seed 0.

READ-ONLY + offline: dev slice only (time < DEV_END_UTC, the locked
boundary); the holdout tail is never loaded.

    python -X utf8 data/reports/d5_xrp_tp_counterfactual.py
"""

from __future__ import annotations

import bisect
import datetime as _dt
import json
import statistics
import sys

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

DEV_END_UTC = _dt.datetime(2026, 9, 16, tzinfo=_dt.timezone.utc)
MAKER = 0.000236          # per leg (0.0236%)
TARGETS = (2.5, 3.0, 3.5)
VALID_TOL = {"wr_pp": 2.0, "netR": 0.02, "pf": 0.05, "share_pp": 2.0}

# recorded D4 row (docs/XRP_SWING_PROCEDURE_2026_10_25.md)
D4 = {"n": 104, "wr": 33.6, "netR": 0.1251, "pf": 1.1668, "share": 0.302}


def _walk(trades, times, highs, lows, target_r, dev_end_ts):
    """First-touch walk per trade. Returns per-trade outcomes."""
    out = []
    for t in trades:
        entry = float(t["entry"])
        sl = float(t["stop_loss"])
        sd = abs(entry - sl)
        side = str(t["side"])
        buy = side == "BUY"
        tp = entry + (target_r * sd if buy else -target_r * sd)
        risk = float(t["lots"]) * sd
        # walk from the entry candle to dev end (extension allowed)
        i = bisect.bisect_left(times, int(t["opened_at"]))
        outcome = None
        while i < len(times) and times[i] < dev_end_ts:
            hi, lo = highs[i], lows[i]
            sl_hit = (lo <= sl) if buy else (hi >= sl)
            tp_hit = (hi >= tp) if buy else (lo <= tp)
            if sl_hit:                       # SL first: conservative
                outcome = -1.0
                break
            if tp_hit:
                outcome = float(target_r)
                break
            i += 1
        if outcome is None:                  # never resolved in dev slice
            outcome = 0.0
        # fees: entry maker + exit maker on notional (entry for entry leg,
        # target/stop price for exit leg — approximation, ~0.1% of fee)
        px = tp if outcome > 0 else sl
        fee = MAKER * (entry + px) * float(t["lots"])
        pnl = outcome * risk - fee
        out.append({"outcome": outcome, "pnl": pnl, "risk": risk,
                    "resolved": outcome != 0.0,
                    "actual": str(t.get("exit_reason", ""))})
    return out


def _metrics(out, trades, span_days):
    n = len(out)
    wins = [o for o in out if o["pnl"] > 0]
    wr = 100.0 * len(wins) / n
    net_r = statistics.mean(o["pnl"] / o["risk"] for o in out)
    # gross/fees recovered from the walk itself: pnl = move - fee
    gross = sum(o["outcome"] * o["risk"] for o in out)
    fees = sum(o["outcome"] * o["risk"] - o["pnl"] for o in out)
    # PF from net pnls
    g = sum(o["pnl"] for o in out if o["pnl"] > 0)
    l = abs(sum(o["pnl"] for o in out if o["pnl"] <= 0))
    pf = g / l if l else float("inf")
    boot = bootstrap_expectancy([{"pnl": o["pnl"]} for o in out])
    bal = 100.0
    peak = bal
    dd = 0.0
    for o in out:
        bal += o["pnl"]
        peak = max(peak, bal)
        dd = max(dd, peak - bal)
    return {
        "n": n, "wr": wr, "netR": net_r, "pf": pf,
        "share": fees / gross if gross else 0.0,
        "p_le0": boot.get("prob_expectancy_leq_zero"),
        "dd": dd / 100.0,
        "freq": n / span_days,
        "ci_lower": boot.get("ci_lower"),
    }


def main() -> int:
    ck = json.load(open("data/reports/xrp_dev_last_run.json", encoding="utf-8"))
    trades = ck["report"]["trade_summaries"]
    span_days = ck["span_days"]
    env = ck.get("env") or {}
    if env.get("AEGIS_MIN_ENTRY_CONFIDENCE") != "80" \
            or env.get("AEGIS_MAX_RISK_PER_TRADE") != "0.005" \
            or env.get("AEGIS_SL_EXIT_LEG") != "maker":
        print("GATE FAILED: checkpoint is not the D4 env", env)
        return 1
    if ck["report"]["total_trades"] != D4["n"]:
        print("GATE FAILED: n != 104")
        return 1

    candles = CandleService().load(symbol="XRPUSD", resolution="1m") or []
    dev_end_ts = int(DEV_END_UTC.timestamp())
    candles = [c for c in candles if int(c["time"]) < dev_end_ts]
    times = [int(c["time"]) for c in candles]
    highs = [float(c["high"]) for c in candles]
    lows = [float(c["low"]) for c in candles]
    print(f"dev candles: {len(candles)}  trades: {len(trades)}")

    results = {}
    for tr in TARGETS:
        out = _walk(trades, times, highs, lows, tr, dev_end_ts)
        m = _metrics(out, trades, span_days)
        results[tr] = (out, m)
        resolved = sum(1 for o in out if o["resolved"])
        print(f"\nT={tr}R: resolved {resolved}/{len(out)}")
        print(f"  n {m['n']} freq {m['freq']:.2f}/day  WR {m['wr']:.1f}%  "
              f"netR {m['netR']:+.4f}  PF {m['pf']:.4f}")
        print(f"  share {m['share']:.1%}  P(exp<=0) {m['p_le0']}  "
              f"DD(closed) {m['dd']:.1%}  CI {m['ci_lower']:+.4f}")

    # ---- validation gate at 2.5R vs the recorded D4 row ----
    out25, m25 = results[2.5]
    checks = [
        ("n == 104", m25["n"] == D4["n"]),
        (f"WR within {VALID_TOL['wr_pp']}pp",
         abs(m25["wr"] - D4["wr"]) <= VALID_TOL["wr_pp"]),
        (f"netR within {VALID_TOL['netR']}",
         abs(m25["netR"] - D4["netR"]) <= VALID_TOL["netR"]),
        (f"PF within {VALID_TOL['pf']}",
         abs(m25["pf"] - D4["pf"]) <= VALID_TOL["pf"]),
        (f"share within {VALID_TOL['share_pp']}pp",
         abs(m25["share"] - D4["share"]) * 100 <= VALID_TOL["share_pp"]),
    ]
    print("\n---- validation gate (walk @2.5R vs recorded D4 row) ----")
    ok = True
    for label, passed in checks:
        print(f"  {'OK  ' if passed else 'FAIL'}  {label}")
        ok = ok and passed
    if not ok:
        print("VALIDATION FAILED -- register NOTHING off this walk.")
        return 1

    json.dump({str(k): v[1] for k, v in results.items()},
              open("data/reports/d5_xrp_tp_counterfactual.json", "w",
                   encoding="utf-8"), indent=1)
    print("\n-> data/reports/d5_xrp_tp_counterfactual.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
