"""D4 exact arithmetic off the XRP D3 checkpoint (2026-10-25).

D4 hypothesis: AEGIS_MAX_RISK_PER_TRADE clamps the per-trade risk
fraction (decision/risk/position_size.py, applied BEFORE
risk_amount = balance * risk_percent) -- the registered DD lever.
Legacy risk on this cell is 1.0% of balance (measured: 0.95-1.01%
after lot flooring). Nothing else changes: same signals, same fills,
same admission (D3 funnel has ZERO open_refused_daily_cap fires, so
lower risk cannot release any refused open), only SIZE.

Invariants this model relies on (verified on the checkpoint):
  - balance chain is sequential (balance_after[i] == balance_before[i+1])
  - risk_amount == risk_per_unit * lots EXACTLY (all 104 trades)
  - gross and fees are both linear in quantity, so
    pnl_new = pnl_old * q_new / q_old EXACTLY
  - R-multiple = pnl / (rpu * q): q cancels => R_new == R_old EXACT
    (as long as q_new >= 1 lot; sub-lot deaths are counted)
  - engine cap = min(risk_percent, cap) then round DOWN to lots

Bars recomputed per cap c: n, freq, netR, PF, share, P(exp<=0)
(bootstrap seed 0, same as harness), closed-chain DD (engine reads
~+1pp higher per D2/D3 observation), WR.

    python -X utf8 data/reports/d4_xrp_riskcap_counterfactual.py
"""

from __future__ import annotations

import json
import statistics
import sys

sys.path.insert(0, ".")

from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402

# ---- recorded D3 row (docs/XRP_SWING_PROCEDURE_2026_10_25.md) ----
D3 = {"n": 104, "netR": 0.1251, "pf": 1.1357, "share": 0.336,
      "wr": 33.6}

CAPS = (0.006, 0.005, 0.0045, 0.004)


def close(a, b, tol):
    return abs(float(a) - float(b)) <= tol


def main() -> int:
    with open("data/reports/xrp_dev_last_run.json", encoding="utf-8") as fh:
        ck = json.load(fh)
    rep = ck["report"]
    env = ck.get("env") or {}
    trades = rep["trade_summaries"]

    # ---- determinism gate ----
    n = rep["total_trades"]
    net_r = statistics.mean(
        t["pnl"] / t["risk_amount"] for t in trades if t.get("risk_amount")
    )
    share = rep["total_fees"] / rep["gross_pnl"] if rep["gross_pnl"] else 0.0
    checks = [
        ("env conf80/rest/p1.0/tp-maker/sl-maker",
         env.get("AEGIS_MIN_ENTRY_CONFIDENCE") == "80"
         and env.get("AEGIS_BACKTEST_ENTRY_LEG") == "rest"
         and env.get("AEGIS_MAKER_FILL_PROBABILITY") == "1.0"
         and env.get("AEGIS_TP_EXIT_LEG") == "maker"
         and env.get("AEGIS_SL_EXIT_LEG") == "maker"),
        ("env has NO risk cap exported (D3 env)",
         not env.get("AEGIS_MAX_RISK_PER_TRADE")),
        ("n == 104", n == D3["n"]),
        ("netR == +0.1251", close(net_r, D3["netR"], 5e-4)),
        ("PF == 1.1357", close(rep["profit_factor"], D3["pf"], 5e-4)),
        ("share == 33.6%", close(share, D3["share"], 5e-3)),
        ("WR == 33.6%", close(rep["win_rate"], D3["wr"], 5e-2)),
        ("chain sequential",
         all(trades[i]["balance_after"] == trades[i + 1]["balance_before"]
             for i in range(len(trades) - 1))),
        ("risk == rpu * lots on every trade",
         all(abs(t["risk_amount"] - t["risk_per_unit"] * t["lots"]) <= 0.01
             for t in trades)),
    ]
    print("---- determinism gate (D3 checkpoint vs recorded D3 row) ----")
    ok = True
    for label, passed in checks:
        print(f"  {'OK  ' if passed else 'FAIL'}  {label}")
        ok = ok and passed
    if not ok:
        print("GATE FAILED -- engine drifted; register NOTHING off this run.")
        return 1

    span_days = ck["span_days"]
    print(f"\nlegacy risk fraction: 1.0% target "
          f"(measured {min(t['risk_amount'] / t['balance_before'] for t in trades):.4f}"
          f"-{max(t['risk_amount'] / t['balance_before'] for t in trades):.4f})")

    results = {}
    for c in CAPS:
        bal = rep["starting_balance"]
        peak = bal
        dd = 0.0
        pnls, new_risks = [], []
        f_new = g_new = 0.0
        sublot = 0
        for t in trades:
            rpu = t["risk_per_unit"]
            q_old = t["lots"]
            q_new = int(c * bal // rpu)          # engine: floor to lots
            if q_new < 1:
                sublot += 1
                continue
            w = q_new / q_old
            pnl_new = t["pnl"] * w               # gross+fees linear in q
            f_new += (t["entry_fee"] + t["exit_fee"]) * w
            g_new += t["gross_pnl"] * w          # signed, as report defines
            risk_new = rpu * q_new
            bal += pnl_new
            peak = max(peak, bal)
            dd = max(dd, peak - bal)
            pnls.append(pnl_new)
            new_risks.append(risk_new)

        n_new = len(pnls)
        net_r_new = statistics.mean(p / r for p, r in zip(pnls, new_risks))
        gw = sum(p for p in pnls if p > 0)
        gl = abs(sum(p for p in pnls if p <= 0))
        pf_new = gw / gl if gl else float("inf")
        share_new = f_new / g_new if g_new else 0.0

        boot = bootstrap_expectancy([{"pnl": p} for p in pnls])
        dd_pct = dd / rep["starting_balance"]
        results[c] = {
            "n": n_new, "sublot": sublot,
            "freq": n_new / span_days,
            "netR": net_r_new, "pf": pf_new, "share": share_new,
            "p_le0": boot.get("prob_expectancy_leq_zero"),
            "dd": dd_pct, "wr": rep["win_rate"],
            "ci_lower": boot.get("ci_lower"),
        }
        print(f"\ncap {c:.4f}: n {n_new} (sublot deaths {sublot}) "
              f"freq {n_new / span_days:.2f}/day")
        print(f"  netR {net_r_new:+.4f} (bar >0)   "
              f"PF {pf_new:.4f} (bar >=1.15)  "
              f"share {share_new:.1%} (bar <=25%)")
        print(f"  P(exp<=0) {results[c]['p_le0']} (bar <=0.20)   "
              f"DD(closed) {dd_pct:.1%} (bar <=20%)   WR {rep['win_rate']:.1f}%")
        print(f"  CI lower {results[c]['ci_lower']:+.4f}")

    with open("data/reports/d4_xrp_riskcap_counterfactual.json", "w",
              encoding="utf-8") as fh:
        json.dump({str(k): v for k, v in results.items()}, fh, indent=1)
    print("\n-> data/reports/d4_xrp_riskcap_counterfactual.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
