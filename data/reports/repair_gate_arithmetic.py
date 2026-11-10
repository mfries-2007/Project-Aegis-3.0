"""Candidate session/admission gate subset arithmetic (2026-10-26).

Post-holdout-miss REPAIR design for DOGE SWING (D6: 5/6 dev, holdout
MISS) and ETH SWING (D14: 7/7 dev, holdout MISS), under the operator's
freq-on-hold decision (CAMPAIGN_STATUS §0).

Method (the XRP D5/D6/D8 validated-walk pattern):
  1. VALIDATION GATE: recompute each cell's FULL dev ledger with these
     exact formulas and require them to reproduce the registered run
     numbers (DOGE D6: netR +0.3033, PF 1.3424, share 20.3%, WR 38.9%,
     DD 14.8%; ETH D14: PF 1.2559, WR 30.21). If the walk cannot
     reproduce the row, it may not predict any subset.
  2. Price every candidate gate on the dev ledger with harness-exact
     bars (netR = mean(pnl/risk), PF = sum(wins)/|sum(losses)| on pnl,
     share = fees/gross, P(exp<=0) = bootstrap seed 0, DD = closed
     chain on balance, rolling-8h void at >12).
  3. The registered gate for each repair round is chosen by TWO-WINDOW
     support (dev + the spent holdout diagnosis) -- NOT by dev lift
     alone, because the failure this repair targets is TRANSFER.

Honesty contract: the holdout is spent and may DESIGN a hypothesis but
can never validate one. Whatever passes dev here is validated only by
FRESH FORWARD data (paper-logged), per the campaign re-open rules.

    python -X utf8 data/reports/repair_gate_arithmetic.py
"""

from __future__ import annotations

import json
import statistics
import sys
from collections import defaultdict
from pathlib import Path

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from decision.session_engine import SessionEngine  # noqa: E402

SESS = SessionEngine()


def sess_of(t):
    import datetime as dt
    o = t["opened_at"]
    if isinstance(o, str):
        o = dt.datetime.fromisoformat(o.replace("Z", "+00:00")).timestamp()
    return SESS.calculate_at(o)["session"]


def load(path):
    d = json.loads(Path(path).read_text(encoding="utf-8"))
    return d["report"]["trade_summaries"]


def bars(trades, balance):
    """Harness-exact bar recomputation over a trade subset."""
    if not trades:
        return None
    trades = sorted(trades, key=lambda t: str(t["closed_at"]))
    pnl = [t["pnl"] for t in trades]
    risk = [t["risk_amount"] for t in trades]
    net_rs = [p / r for p, r in zip(pnl, risk) if r]
    wins = [p for p in pnl if p > 0]
    losses = [p for p in pnl if p <= 0]
    gross = sum(t["gross_pnl"] for t in trades)
    fees = sum(t["total_fees"] for t in trades)
    pf = (sum(wins) / abs(sum(losses))) if losses and sum(losses) != 0 else float("inf")
    # closed-chain drawdown on balance
    bal = balance
    peak = balance
    dd = 0.0
    for p in pnl:
        bal += p
        peak = max(peak, bal)
        dd = max(dd, peak - bal)
    # rolling 8h void (entry times)
    import datetime as dt
    opened = []
    for t in trades:
        o = t["opened_at"]
        if isinstance(o, str):
            o = dt.datetime.fromisoformat(o.replace("Z", "+00:00")).timestamp()
        opened.append(o)
    opened.sort()
    r8 = 0
    j = 0
    for i in range(len(opened)):
        while opened[i] - opened[j] > 8 * 3600:
            j += 1
        r8 = max(r8, i - j + 1)
    boot = bootstrap_expectancy([{"pnl": p} for p in pnl]) if pnl else {}
    return {
        "n": len(trades),
        "netR": round(statistics.mean(net_rs), 4),
        "PF": round(pf, 4),
        "share_pct": round(100.0 * fees / gross, 1) if gross > 0 else None,
        "P_le0": round(boot.get("prob_expectancy_leq_zero", float("nan")), 4),
        "DD_pct": round(100.0 * dd / balance, 1),
        "WR": round(100.0 * sum(1 for p in pnl if p > 0) / len(pnl), 1),
        "gross": round(gross, 4),
        "fees": round(fees, 4),
        "rolling8h_max": r8,
        "CI_lower": round(boot.get("ci_lower", float("nan")), 4),
    }


def split_report(trades, label, balance, candidates):
    print(f"\n=== {label} (n={len(trades)}) ===")
    full = bars(trades, balance)
    print(f"  FULL   : {json.dumps(full)}")
    for name, fn in candidates.items():
        sub = [t for t in trades if fn(t)]
        b = bars(sub, balance)
        if b is None:
            print(f"  {name:14s}: EMPTY")
            continue
        print(f"  {name:14s}: {json.dumps(b)}")


def main():
    # ---------------- DOGE ----------------
    doge = load("data/reports/doge_dev_last_run.json")
    # validation gate vs registered D6 row
    v = bars(doge, 25.0)
    ok_doge = (
        abs(v["netR"] - 0.3033) < 0.002
        and abs(v["PF"] - 1.3424) < 0.01
        and abs(v["share_pct"] - 20.3) < 0.5
        and abs(v["WR"] - 38.9) < 0.5
    )
    print(f"VALIDATION DOGE full-ledger vs D6 registered: {json.dumps(v)}")
    print(f"  -> {'PASS' if ok_doge else 'FAIL -- walk may not predict subsets'}")
    if ok_doge:
        conf_split = defaultdict(list)
        for t in doge:
            c = t.get("confidence") or 0
            conf_split["85+" if c >= 85 else "80-84"].append(t)
        for k in conf_split:
            print(f"  dev conf {k}: n={len(conf_split[k])} "
                  f"meanR={statistics.mean([t['r_multiple'] for t in conf_split[k]]):+.3f}")
        split_report(doge, "DOGE DEV D6 candidates", 25.0, {
            "excl_ASIA": lambda t: sess_of(t) != "ASIA",
            "excl_AFTER": lambda t: sess_of(t) != "AFTER_HOURS",
            "excl_NY_AH": lambda t: sess_of(t) not in ("NEWYORK", "AFTER_HOURS"),
            "excl_ASIA_LNY": lambda t: sess_of(t) not in ("ASIA", "LONDON_NEWYORK"),
            "conf_85": lambda t: (t.get("confidence") or 0) >= 85,
        })

    # ---------------- ETH ----------------
    eth = load("data/reports/eth_dev_last_run.json")
    ve = bars(eth, 50.0)
    ok_eth = (
        abs(ve["PF"] - 1.2559) < 0.01
        and abs(ve["WR"] - 30.21) < 0.5
    )
    print(f"\nVALIDATION ETH full-ledger vs D14 registered: {json.dumps(ve)}")
    print(f"  -> {'PASS' if ok_eth else 'FAIL -- walk may not predict subsets'}")
    if ok_eth:
        split_report(eth, "ETH DEV D14 candidates", 50.0, {
            "excl_NY_AH": lambda t: sess_of(t) not in ("NEWYORK", "AFTER_HOURS"),
            "excl_AFTER": lambda t: sess_of(t) != "AFTER_HOURS",
            "excl_ASIA": lambda t: sess_of(t) != "ASIA",
            "conf_85": lambda t: (t.get("confidence") or 0) >= 85,
        })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
