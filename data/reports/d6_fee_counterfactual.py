"""D6 exact arithmetic off the D2-reproduction checkpoint (2026-10-25).

D6 hypothesis: AEGIS_SL_EXIT_LEG=maker reprices STOP LOSS exits at the
maker rate (stop-limit resting AT the stop price, filled by touch --
the engine's own fill model). Nothing else changes: same fills, same
exit prices, same admission (no fee gate fires in this cell), so the
ledger is D2's with only SL exit fees moved.

This script:
  1. GATES on determinism: the reproduction checkpoint must reproduce
    the recorded D2 row (n=72, netR +0.2756, PF 1.3075, share 28.9%,
    WR 38.9%) before any arithmetic is printed. A mismatch means the
    engine drifted and NO prediction may be registered off it.
  2. Reprices every STOP LOSS exit_fee: exit_fee * maker_rate/taker_rate.
  3. Recomputes every bar the D6 run will be judged on:
    share = new_fees / gross, netR = mean(new_pnl / risk_amount),
    PF from new pnls, P(exp<=0) via the SAME bootstrap the harness
    uses (backtesting.bootstrap, seed 0), DD on the closed balance
    chain (approximation noted), freq/n/WR unchanged by construction.

    python -X utf8 data/reports/d6_fee_counterfactual.py
"""

from __future__ import annotations

import json
import statistics
import sys

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from config.instruments import fee_rate  # noqa: E402

# ---- recorded D2 row (docs/DOGE_SWING_PROCEDURE_2026_10_24.md) ----
D2 = {"n": 72, "netR": 0.2756, "pf": 1.3075, "share": 0.289, "wr": 38.9}


def close(a, b, tol):
    return abs(float(a) - float(b)) <= tol


def main() -> int:
    with open("data/reports/doge_dev_last_run.json", encoding="utf-8") as fh:
        ck = json.load(fh)
    rep = ck["report"]
    env = ck.get("env") or {}

    # ---- determinism gate ----
    trades = rep["trade_summaries"]
    n = rep["total_trades"]
    net_r = statistics.mean(
        t["pnl"] / t["risk_amount"] for t in trades if t.get("risk_amount")
    )
    share = rep["total_fees"] / rep["gross_pnl"] if rep["gross_pnl"] else 0.0
    checks = [
        ("env has no SL leg exported (D2 env)",
         env.get("AEGIS_SL_EXIT_LEG") is None),
        ("env conf80/rest/p1.0/tp-maker",
         env.get("AEGIS_MIN_ENTRY_CONFIDENCE") == "80"
         and env.get("AEGIS_BACKTEST_ENTRY_LEG") == "rest"
         and env.get("AEGIS_MAKER_FILL_PROBABILITY") == "1.0"
         and env.get("AEGIS_TP_EXIT_LEG") == "maker"),
        ("n == 72", n == D2["n"]),
        ("netR == +0.2756", close(net_r, D2["netR"], 5e-4)),
        ("PF == 1.3075", close(rep["profit_factor"], D2["pf"], 5e-4)),
        ("share == 28.9%", close(share, D2["share"], 5e-4)),
        ("WR == 38.9%", close(rep["win_rate"], D2["wr"], 5e-2)),
    ]
    print("---- determinism gate (reproduction vs recorded D2 row) ----")
    ok = True
    for label, passed in checks:
        print(f"  {'OK  ' if passed else 'FAIL'}  {label}")
        ok = ok and passed
    if not ok:
        print("GATE FAILED -- engine drifted; register NOTHING off this run.")
        return 1

    # ---- reprice SL exits ----
    r_t = fee_rate("DOGEUSD", "taker")
    r_m = fee_rate("DOGEUSD", "maker")
    print(f"\nrates: taker {r_t:.6f}  maker {r_m:.6f}  "
          f"ratio {r_m / r_t:.3f}")

    new_pnls = []
    saved = 0.0
    n_sl = 0
    for t in trades:
        delta = 0.0
        if "STOP LOSS" in str(t.get("exit_reason", "")).upper():
            n_sl += 1
            delta = float(t["exit_fee"]) * (1.0 - r_m / r_t)
        saved += delta
        new_pnls.append(float(t["pnl"]) + delta)

    old_fees = rep["total_fees"]
    new_fees = old_fees - saved
    gross = rep["gross_pnl"]
    new_share = new_fees / gross
    new_net_r = statistics.mean(
        p / t["risk_amount"]
        for t, p in zip(trades, new_pnls) if t.get("risk_amount")
    )
    gw = sum(p for p in new_pnls if p > 0)
    gl = abs(sum(p for p in new_pnls if p <= 0))
    new_pf = gw / gl if gl else float("inf")
    boot = bootstrap_expectancy([{"pnl": p} for p in new_pnls])
    p_le0 = boot.get("prob_expectancy_leq_zero")

    # closed-chain DD (approximation: engine may include open-position
    # equity; deltas are ~+0.007/trade so the difference is <0.3pp)
    bal = rep["starting_balance"]
    peak = bal
    dd = 0.0
    for p in new_pnls:
        bal += p
        peak = max(peak, bal)
        dd = max(dd, peak - bal)
    dd_pct = dd / rep["starting_balance"]

    print(f"\nSL exits: {n_sl} / {n} trades repriced")
    print(f"fees      {old_fees:.4f} -> {new_fees:.4f}  "
          f"(saved {saved:.4f})")
    print(f"share     {share:.1%} -> {new_share:.1%}   bar <=25%  "
          f"{'PASS' if new_share <= 0.25 else 'FAIL'}")
    print(f"netR      {net_r:+.4f} -> {new_net_r:+.4f}   bar >0     "
          f"{'PASS' if new_net_r > 0 else 'FAIL'}")
    print(f"PF        {rep['profit_factor']:.4f} -> {new_pf:.4f}  "
          f"bar >=1.15 {'PASS' if new_pf >= 1.15 else 'FAIL'}")
    print(f"P(exp<=0) from bootstrap on adjusted pnls: {p_le0}  "
          f"bar <=0.20 {'PASS' if (p_le0 is not None and p_le0 <= 0.20) else 'FAIL'}")
    print(f"DD(closed chain) ~ {dd_pct:.1%}  bar <=20%  "
          f"{'PASS' if dd_pct <= 0.20 else 'FAIL'}")
    print(f"n/freq/WR unchanged by construction: {n} / "
          f"{n / ck['span_days']:.2f}/day / {rep['win_rate']:.1f}% "
          f"(freq bar 2.0 still FAIL)")
    print(f"95% CI lower (adjusted): {boot.get('ci_lower'):+.4f}")

    out = {
        "gate": "PASS",
        "n": n, "n_sl": n_sl,
        "fees_old": old_fees, "fees_new": new_fees, "saved": saved,
        "share_old": share, "share_new": new_share,
        "netR_old": net_r, "netR_new": new_net_r,
        "pf_old": rep["profit_factor"], "pf_new": new_pf,
        "p_leq0_new": p_le0, "dd_new_closed": dd_pct,
        "ci_lower_new": boot.get("ci_lower"),
        "freq": n / ck["span_days"],
        "rates": {"taker": r_t, "maker": r_m},
    }
    with open("data/reports/d6_fee_counterfactual.json", "w",
              encoding="utf-8") as fh:
        json.dump(out, fh, indent=1)
    print("\n-> data/reports/d6_fee_counterfactual.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
