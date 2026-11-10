"""D8 session attribution (OFFLINE, pre-registration) — XRP D4 ledger.

D8 hypothesis under measurement: restricting entries to high-volatility
sessions raises avg gross move per trade (attacking the 30.2% fee
share) and net expectancy, at the cost of n (never claims freq).

Method: bucket every D4 trade by SessionEngine.calculate_at(opened_at)
(the engine's own deterministic session map — time is known at entry,
no lookahead), then recompute all pre-registered bars for each
candidate allowlist exactly as the harness defines them:
share = sum(fees) / sum(gross_pnl) signed, netR = mean(pnl/risk), PF
from net pnls, P(exp<=0) via bootstrap seed 0, DD closed-chain.

CAVEAT (named at registration): gating admission frees slot time, so
the engine run may admit marginal candidates the subset never saw
(the D1 drift mechanism) — economics bands are registered around the
subset, n gets a directional band.

    python -X utf8 data/reports/d8_xrp_session_attribution.py
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from decision.session_engine import SessionEngine  # noqa: E402

D4 = {"n": 104, "wr": 33.6, "netR": 0.1251, "pf": 1.1668,
      "share": 0.302, "p_le0": 0.2432, "dd": 0.071}

ALLOWLISTS = {
    "LNY+NY (12-21)": {"LONDON_NEWYORK", "NEWYORK"},
    "LON+LNY+NY (07-21)": {"LONDON", "LONDON_NEWYORK", "NEWYORK"},
    "LNY only (12-16)": {"LONDON_NEWYORK"},
    "LON+LNY (07-16)": {"LONDON", "LONDON_NEWYORK"},
    "EXCL_ASIA (07-24)": {"LONDON", "LONDON_NEWYORK", "NEWYORK",
                           "AFTER_HOURS"},
    "EXCL_ASIA+NY": {"LONDON", "LONDON_NEWYORK", "AFTER_HOURS"},
}


def metrics(rows):
    n = len(rows)
    if not n:
        return None
    pnls = [r["pnl"] for r in rows]
    net_r = statistics.mean(r["pnl"] / r["risk"] for r in rows)
    gross = sum(r["gross"] for r in rows)
    fees = sum(r["fees"] for r in rows)
    g = sum(p for p in pnls if p > 0)
    l = abs(sum(p for p in pnls if p <= 0))
    boot = bootstrap_expectancy([{"pnl": p} for p in pnls])
    bal = 100.0
    peak = bal
    dd = 0.0
    for p in pnls:
        bal += p
        peak = max(peak, bal)
        dd = max(dd, peak - bal)
    moves = [r["gross"] / r["notional"] for r in rows if r["notional"]]
    return {
        "n": n,
        "wr": 100.0 * sum(1 for p in pnls if p > 0) / n,
        "netR": net_r,
        "pf": g / l if l else float("inf"),
        "share": fees / gross if gross else float("inf"),
        "p_le0": boot.get("prob_expectancy_leq_zero"),
        "dd": dd / 100.0,
        "avg_move_pct": 100.0 * statistics.mean(moves) if moves else 0.0,
        "ci_lower": boot.get("ci_lower"),
    }


def main() -> int:
    ck = json.load(open("data/reports/xrp_dev_last_run.json", encoding="utf-8"))
    env = ck.get("env") or {}
    if env.get("AEGIS_MAX_RISK_PER_TRADE") != "0.005" \
            or ck["report"]["total_trades"] != D4["n"]:
        print("GATE FAILED: checkpoint is not the D4 run", env)
        return 1

    eng = SessionEngine()
    by_sess = defaultdict(list)
    rows_all = []
    for t in ck["report"]["trade_summaries"]:
        sess = eng.calculate_at(int(t["opened_at"]))["session"]
        row = {
            "pnl": float(t["pnl"]),
            "risk": float(t["risk_amount"]),
            "gross": float(t["gross_pnl"]),
            "fees": float(t["entry_fee"]) + float(t["exit_fee"]),
            "notional": float(t["lots"]) * float(t["entry"]),
        }
        by_sess[sess].append(row)
        rows_all.append(row)

    print("---- per-session (D4 trades, engine's own session map) ----")
    for s in ("ASIA", "LONDON", "LONDON_NEWYORK", "NEWYORK", "AFTER_HOURS"):
        m = metrics(by_sess.get(s) or [])
        if not m:
            print(f"  {s:<17} n=0")
            continue
        print(f"  {s:<17} n={m['n']:>3}  WR {m['wr']:5.1f}  "
              f"netR {m['netR']:+.4f}  PF {m['pf']:.4f}  "
              f"share {m['share']:>7.1%}  move {m['avg_move_pct']:.3f}%  "
              f"P {m['p_le0']}")

    print("\n---- candidate allowlists ----")
    out = {}
    for name, keep in ALLOWLISTS.items():
        rows = [r for s, rs in by_sess.items() if s in keep for r in rs]
        m = metrics(rows)
        if not m:
            continue
        out[name] = m
        bars = [
            ("exp", m["netR"] > 0),
            ("P<=.20", (m["p_le0"] or 1) <= 0.20),
            ("PF>=1.15", m["pf"] >= 1.15),
            ("share<=25", m["share"] <= 0.25),
            ("DD<=20", m["dd"] <= 0.20),
        ]
        marks = " ".join(f"{k}:{'Y' if v else 'n'}" for k, v in bars)
        print(f"  {name:<22} n={m['n']:>3} freq {m['n'] / 91.3:.2f}/day  "
              f"WR {m['wr']:.1f}  netR {m['netR']:+.4f}  PF {m['pf']:.4f}  "
              f"share {m['share']:.1%}  P {m['p_le0']}  DD {m['dd']:.1%}")
        print(f"      bars: {marks}   avg move {m['avg_move_pct']:.3f}%  "
              f"CI {m['ci_lower']:+.4f}")

    json.dump(out, open("data/reports/d8_xrp_session_attribution.json", "w",
                        encoding="utf-8"), indent=1)
    print("\n-> data/reports/d8_xrp_session_attribution.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
