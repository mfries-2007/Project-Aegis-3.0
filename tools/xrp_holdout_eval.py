"""One-shot HOLDOUT evaluation of the frozen XRP SWING candidate.

    python -X utf8 -m tools.xrp_holdout_eval

Candidate frozen at D8 (5/6 dev bars PASS — share and P cleared that
round) under the OPERATOR'S WRITTEN FREQUENCY-BAR EXCEPTION recorded
2026-10-25 23:50 in docs/XRP_SWING_PROCEDURE_2026_10_25.md: bar 4
(freq >= 2.0/day) is EXCLUDED from pass/fail for this run and reported
as an observation only; bars 1, 2, 3, 5 stay in force unchanged, and
the overtrade void (rolling 8h > 12) still voids the run — the
exception waives the FLOOR, never the CEILING.

This mirror of tools/xrp_dev_harness runs the same metric code over
ONLY the untouched holdout tail (time >= DEV_END_UTC, imported from
the harness so the Phase-C boundary cannot drift), under the FROZEN
D8 config (conf>=80, rest entries p=1.0, TP maker, SL maker, risk cap
0.005, session allowlist LONDON/LONDON_NEWYORK/NEWYORK/AFTER_HOURS —
set here before the engine import; AEGIS_SESSION_ALLOWLIST is what
makes decision_engine's D8 gate refuse ASIA-window entries).

ONE SHOT. The pre-registered rule: the same bars, no tuning follows
regardless of outcome. A pass is reported as "holdout evidence under
an operator freq exception" — never as a 6/6 cell — and it does not
by itself authorize live trading (paper-trade + operator pack remain
in front of it). A miss means the dev edge did not transfer and the
operator gets BOTH numbers; revising after this run would spend the
last untouched sample, which is exactly what the procedure forbids.
"""

from __future__ import annotations

import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

# ---- FROZEN CANDIDATE CONFIG (D8 row; mirrors the dev harness) ----
os.environ.setdefault("AEGIS_MIN_ENTRY_CONFIDENCE", "80")
os.environ.setdefault("AEGIS_MAX_RISK_PER_TRADE", "0.005")
os.environ.setdefault("AEGIS_BACKTEST_ENTRY_LEG", "rest")
os.environ.setdefault("AEGIS_MAKER_FILL_PROBABILITY", "1.0")
os.environ.setdefault("AEGIS_TP_EXIT_LEG", "maker")
os.environ.setdefault("AEGIS_SL_EXIT_LEG", "maker")
os.environ.setdefault(
    "AEGIS_SESSION_ALLOWLIST",
    "LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS",
)

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402
# Bars + split imported so nothing can drift from the dev harness:
from tools.xrp_dev_harness import (  # noqa: E402
    BALANCE,
    DD_BAR,
    DEV_END_UTC,
    FEE_SHARE_BAR,
    FREQ_FLOOR,
    OVERTRADE_VOID,
    P_LE0_BAR,
    PF_BAR,
    _rolling_8h_max,
)


def main():
    candles = CandleService().load(symbol="XRPUSD", resolution="1m")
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

    print("========================================")
    print("XRP SWING -- HOLDOUT (ONE SHOT, frozen D8,")
    print("               operator freq-bar exception)")
    print("========================================")
    print(f"holdout     : {len(holdout)} candles ({span_days:.1f} days)")
    print(f"dev         : {dev_n} candles NEVER loaded (spent)")
    print(f"capital     : ${BALANCE}")
    print(f"min conf    : {os.environ.get('AEGIS_MIN_ENTRY_CONFIDENCE')}")
    print(f"risk cap    : {os.environ.get('AEGIS_MAX_RISK_PER_TRADE')}")
    print(f"exec model  : entry={os.environ.get('AEGIS_BACKTEST_ENTRY_LEG')} "
          f"p={os.environ.get('AEGIS_MAKER_FILL_PROBABILITY')} "
          f"tp-exit={os.environ.get('AEGIS_TP_EXIT_LEG')} "
          f"sl-exit={os.environ.get('AEGIS_SL_EXIT_LEG')}")
    print(f"sessions    : {os.environ.get('AEGIS_SESSION_ALLOWLIST')}")

    result = BacktestRunner(AnalysisService()).run(
        candles=holdout,
        balance=BALANCE,
        symbol="XRPUSD",
        trade_mode="SWING",
    )
    report = result["report"]

    _ck = Path("data/reports/xrp_holdout_last_run.json")
    _ck.write_text(json.dumps({
        "report": report,
        "n_trades": len(
            (result.get("result") or {}).get("completed_trades") or []
        ),
        "holdout_candles": len(holdout),
        "span_days": span_days,
        "frozen": "D8 + operator freq exception 2026-10-25 23:50",
        "env": {
            k: os.environ.get(k) for k in (
                "AEGIS_MIN_ENTRY_CONFIDENCE",
                "AEGIS_MAX_RISK_PER_TRADE",
                "AEGIS_BACKTEST_ENTRY_LEG",
                "AEGIS_MAKER_FILL_PROBABILITY",
                "AEGIS_TP_EXIT_LEG",
                "AEGIS_SL_EXIT_LEG",
                "AEGIS_SESSION_ALLOWLIST",
            )
        },
    }, indent=2, default=str), encoding="utf-8")
    print(f"raw numbers checkpointed -> {_ck}")

    n = report["total_trades"]
    pf = report["profit_factor"]
    net = report["net_pnl"]
    gross = report["gross_pnl"]
    fees = report["total_fees"]
    dd_pct = report["max_drawdown"] / BALANCE
    fee_share = (fees / gross) if gross else float("inf")
    per_day = n / span_days if span_days else 0.0

    trades = (result.get("result") or {}).get("completed_trades") or []
    opened = [t["opened_at"] for t in trades] if trades else []
    net_rs = [
        t["pnl"] / t["risk_amount"]
        for t in (report.get("trade_summaries") or [])
        if t.get("risk_amount")
    ]
    net_r = statistics.mean(net_rs) if net_rs else None

    boot = bootstrap_expectancy(trades) if trades else {}
    p_le0 = boot.get("prob_expectancy_leq_zero")

    print()
    print("---- frozen-candidate bars (freq per operator exception) ----")
    rows = [
        ("1 expectancy > 0",
         (net_r > 0) if net_r is not None else None,
         f"{net_r:+.4f}R net" if net_r is not None else "n/a"),
        ("1 P(exp<=0) <= 0.20", p_le0 is not None and p_le0 <= P_LE0_BAR,
         f"{p_le0:.4f}" if p_le0 is not None else "n/a"),
        ("2 PF >= 1.15", pf >= PF_BAR, f"{pf:.4f}"),
        ("3 fee share <= 25%", fee_share <= FEE_SHARE_BAR,
         f"{fee_share:.1%}"),
        ("4 freq (EXCEPTION, observed)", None,
         f"{per_day:.2f}/day (floor {FREQ_FLOOR}; waived 2026-10-25)"),
        ("5 drawdown <= 20%", dd_pct <= DD_BAR, f"{dd_pct:.1%}"),
    ]
    verdicts = []
    for label, ok, detail in rows:
        verdicts.append(ok)
        mark = "PASS" if ok else ("----" if ok is None else "FAIL")
        print(f"  {mark}  {label:30s} {detail}")

    r8 = _rolling_8h_max(opened)
    voided = bool(trades) and r8 > OVERTRADE_VOID

    print()
    print(f"  trades        : {n}")
    print(f"  win rate      : {report['win_rate']:.1f}%")
    print(f"  net PnL       : {net:+.4f} on ${BALANCE} "
          f"({report['return_percent']:+.2f}%)")
    print(f"  fees / gross  : {fees:.4f} / {gross:.4f}")
    print(f"  max drawdown  : {report['max_drawdown']:.4f} ({dd_pct:.1%})")
    print(f"  rolling 8h max: {r8} "
          f"({'VOID' if voided else 'ok'}; void if > {OVERTRADE_VOID})")
    print(f"  95% CI lower  : {boot.get('ci_lower')}")

    passed = (not voided) and all(v for v in verdicts if v is not None)
    print()
    if voided:
        print("HOLDOUT VERDICT: VOID (overtrade: rolling 8h > "
              f"{OVERTRADE_VOID})")
    else:
        print("HOLDOUT VERDICT:",
              "PASS (bars 1/2/3/5) -- HOLDOUT EVIDENCE UNDER THE "
              "OPERATOR FREQ EXCEPTION, not a 6/6 cell; paper-trade "
              "(step 8) still gates any live use"
              if passed else
              "MISS -- the dev edge did not transfer; NO retuning "
              "follows (pre-registered: there is no unseen data left)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
