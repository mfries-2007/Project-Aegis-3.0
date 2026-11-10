"""One-shot HOLDOUT evaluation of the frozen DOGE SCALP candidate.

    python -X utf8 -m tools.doge_scalp_holdout_eval

FREEZE: D3 (2026-10-29), the first cell in the SCALP loop to clear all
six scored bars on dev - fee share 17.1%, DD 16.2%, PF 1.4260,
netR +0.2614, P(exp<=0) 0.0598, n=100.

Pre-registered BEFORE this run in docs/SCALP_PROCEDURES_2026_10_27.md,
Round log - DOGE SCALP, HOLDOUT row: same six bars, same void rule,
no retuning follows regardless of outcome.

This mirrors tools/doge_dev_harness exactly - boundary and bar
constants imported from tools.scalp_dev_harness so the Phase-C split
cannot drift - but loads ONLY the untouched tail (time >= DEV_END_UTC),
under the FROZEN D3 environment:

    AEGIS_SESSION_ALLOWLIST = LONDON,LONDON_NEWYORK,NEWYORK
    AEGIS_MIN_ENTRY_CONFIDENCE = 75
    AEGIS_BACKTEST_ENTRY_LEG = rest, p = 1.0
    AEGIS_TP_EXIT_LEG = maker, AEGIS_SL_EXIT_LEG = maker
    capital $25, SCALP, DOGEUSD, 2 slots, 5% daily cap (engine default)

Set before the engine import, so the run is configured by the module
and not by whatever the caller exported.

ONE SHOT. A PASS is holdout evidence, not a licence - step 7
(paper-trade, >= 30 closed outcomes) still gates any live use of this
cell, and DOGE still cannot size one lot at $2.80 (see
docs/GO_LIVE_2026_10_31.md). A MISS means the dev edge did not
transfer: both numbers are recorded and NO retuning follows, because
this tail is the only unseen sample the cell has.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

# ---- FROZEN D3 CONFIG (set before any engine import) ----
os.environ["AEGIS_SESSION_ALLOWLIST"] = "LONDON,LONDON_NEWYORK,NEWYORK"
os.environ["AEGIS_MIN_ENTRY_CONFIDENCE"] = "75"
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"
os.environ["AEGIS_TP_EXIT_LEG"] = "maker"
os.environ["AEGIS_SL_EXIT_LEG"] = "maker"

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402
from tools.scalp_dev_harness import (  # noqa: E402
    CELLS,
    DD_BAR,
    DEV_END_UTC,
    FEE_SHARE_BAR,
    FREQ_FLOOR,
    MODE,
    N_MIN,
    OVERTRADE_VOID,
    P_LE0_BAR,
    PF_BAR,
    _rolling_8h_max,
)

KEY = "doge"


def main():
    cell = CELLS[KEY]
    symbol, balance = cell["symbol"], cell["balance"]

    candles = CandleService().load(symbol=symbol, resolution="1m")
    if not candles:
        print("NO CANDLES")
        return 2

    dev_end = DEV_END_UTC.timestamp()
    holdout = [c for c in candles if c["time"] >= dev_end]
    dev_n = len(candles) - len(holdout)
    if not holdout:
        print("NO HOLDOUT CANDLES")
        return 2
    span_days = (holdout[-1]["time"] - holdout[0]["time"]) / 86400.0

    print("=" * 40)
    print(f"{symbol} {MODE} -- HOLDOUT (ONE SHOT, frozen D3)")
    print("=" * 40)
    print(f"holdout     : {len(holdout)} candles ({span_days:.1f} days)")
    print(f"dev         : {dev_n} candles NEVER loaded (spent)")
    print(f"capital     : ${balance}")
    print(f"session     : {os.environ['AEGIS_SESSION_ALLOWLIST']}")
    print(f"min conf    : {os.environ['AEGIS_MIN_ENTRY_CONFIDENCE']}")
    print(f"exec model  : entry={os.environ['AEGIS_BACKTEST_ENTRY_LEG']} "
          f"p={os.environ['AEGIS_MAKER_FILL_PROBABILITY']} "
          f"tp-exit={os.environ['AEGIS_TP_EXIT_LEG']} "
          f"sl-exit={os.environ['AEGIS_SL_EXIT_LEG']}")

    result = BacktestRunner(AnalysisService()).run(
        candles=holdout,
        balance=balance,
        symbol=symbol,
        trade_mode=MODE,
    )
    report = result["report"]
    completed = (result.get("result") or {}).get("completed_trades") or []

    ck = Path("data/reports/doge_scalp_holdout_last_run.json")
    ck.write_text(json.dumps({
        "report": report,
        "n_trades": len(completed),
        "holdout_candles": len(holdout),
        "span_days": span_days,
        "frozen": "D3 session block + conf75 + maker legs",
        "env": {k: os.environ[k] for k in (
            "AEGIS_SESSION_ALLOWLIST", "AEGIS_MIN_ENTRY_CONFIDENCE",
            "AEGIS_BACKTEST_ENTRY_LEG", "AEGIS_MAKER_FILL_PROBABILITY",
            "AEGIS_TP_EXIT_LEG", "AEGIS_SL_EXIT_LEG",
        )},
    }, indent=2, default=str), encoding="utf-8")
    print(f"raw numbers checkpointed -> {ck}")

    n = report["total_trades"]
    pf = report["profit_factor"]
    gross = report["gross_pnl"]
    fees = report["total_fees"]
    dd_pct = report["max_drawdown"] / balance
    fee_share = (fees / gross) if gross else float("inf")
    per_day = n / span_days if span_days else 0.0

    net_rs = [
        t["pnl"] / t["risk_amount"]
        for t in (report.get("trade_summaries") or [])
        if t.get("risk_amount")
    ]
    net_r = statistics.mean(net_rs) if net_rs else None

    boot = bootstrap_expectancy(completed) if completed else {}
    p_le0 = boot.get("prob_expectancy_leq_zero")

    # Sample-adequacy gate (section 0): n < 20 is a BASELINE, no verdict.
    if n < N_MIN:
        print()
        print(f"BASELINE ONLY - n={n} < {N_MIN}: the holdout produced too")
        print("few trades to score. This is a reported outcome, not a")
        print("pass and not a miss, and it does NOT spend the sample:")
        print("the tail remains untouched and the cell stays NOT READY.")
        return 3

    print()
    print("---- pre-registered bars (section 5; freq printed, unscored) ----")
    rows = [
        ("1 expectancy > 0",
         (net_r is not None and net_r > 0),
         f"{net_r:+.4f}R net" if net_r is not None else "n/a"),
        ("1 P(exp<=0) <= 0.20",
         p_le0 is not None and p_le0 <= P_LE0_BAR,
         f"{p_le0:.4f}" if p_le0 is not None else "n/a"),
        ("2 PF >= 1.15", pf >= PF_BAR, f"{pf:.4f}"),
        ("3 fee share <= 25%", fee_share <= FEE_SHARE_BAR,
         f"{fee_share:.1%}"),
        ("4 freq >= 2.0/day (UNSCORED)", None,
         f"{per_day:.2f}/day (floor {FREQ_FLOOR}; operator hold)"),
        ("5 drawdown <= 20%", dd_pct <= DD_BAR, f"{dd_pct:.1%}"),
    ]
    verdicts = []
    for label, ok, detail in rows:
        verdicts.append(ok)
        mark = "PASS" if ok else ("----" if ok is None else "FAIL")
        print(f"  {mark}  {label:34s} {detail}")

    opened = [t["opened_at"] for t in completed] if completed else []
    r8 = _rolling_8h_max(opened)
    voided = bool(completed) and r8 > OVERTRADE_VOID

    print()
    print(f"  trades        : {n}")
    print(f"  win rate      : {report['win_rate']:.1f}%")
    print(f"  net PnL       : {report['net_pnl']:+.4f} on ${balance} "
          f"({report['return_percent']:+.2f}%)")
    print(f"  fees / gross  : {fees:.4f} / {gross:.4f}")
    print(f"  max drawdown  : {report['max_drawdown']:.4f} ({dd_pct:.1%})")
    print(f"  rolling 8h max: {r8} "
          f"({'VOID' if voided else 'ok'}; void if > {OVERTRADE_VOID})")
    print(f"  95% CI lower  : {boot.get('ci_lower')}")
    if report.get("trade_summaries"):
        streak = best = 0
        for t in report["trade_summaries"]:
            streak = streak + 1 if float(t.get("pnl") or 0) < 0 else 0
            best = max(best, streak)
        print(f"  loss streak   : {best}")

    passed = (not voided) and all(v for v in verdicts if v is not None)
    print()
    if voided:
        print(f"HOLDOUT VERDICT: VOID (overtrade: rolling 8h > "
              f"{OVERTRADE_VOID})")
    else:
        print("HOLDOUT VERDICT:",
              "PASS - the dev edge transferred to unseen data. "
              "Step 7 (paper, >= 30 closed outcomes) still gates any "
              "live use, and the $2.80 capital block still stands."
              if passed else
              "MISS - the dev edge did not transfer. NO retuning "
              "follows (pre-registered: this was the only unseen "
              "sample the cell had). Both numbers are recorded.")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
