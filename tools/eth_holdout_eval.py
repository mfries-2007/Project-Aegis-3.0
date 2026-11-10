"""One-shot HOLDOUT evaluation of the frozen ETH SWING candidate.

    python -X utf8 -m tools.eth_holdout_eval

The candidate was frozen at D14 (2026-10-24, all 7 dev bars PASS --
docs/ETH_SWING_PROCEDURE_2026_10_22.md HOLDOUT pre-reg row). This
mirror of tools/eth_dev_harness runs the same metric code over ONLY
the untouched holdout tail (time >= DEV_END_UTC, imported from the
harness so the Phase-C boundary cannot drift), under the FROZEN
configuration.

ONE SHOT. The pre-registered decision rule: the same seven bars,
no tuning follows regardless of outcome. PASS is evidence for
paper-trading (procedure step 8); a miss means the dev edge did not
transfer and the operator gets BOTH numbers -- revising after this
run would spend the last untouched sample, which is exactly what the
procedure forbids.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

sys.path.insert(0, ".")

# ---- FROZEN CANDIDATE CONFIG (D14 row; mirrors the dev harness) ----
os.environ.setdefault("AEGIS_MIN_ENTRY_CONFIDENCE", "80")
os.environ.setdefault("AEGIS_MAX_RISK_PER_TRADE", "0.004")
os.environ.setdefault("AEGIS_BACKTEST_ENTRY_LEG", "rest")
os.environ.setdefault("AEGIS_MAKER_FILL_PROBABILITY", "1.0")
os.environ.setdefault("AEGIS_TP_EXIT_LEG", "maker")

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402
# Bars + split imported so nothing can drift from the dev harness:
from tools.eth_dev_harness import (  # noqa: E402
    BALANCE,
    DD_BAR,
    DEV_END_UTC,
    FEE_SHARE_BAR,
    FREQ_TARGET,
    P_LE0_BAR,
    PF_BAR,
)


def main():
    candles = CandleService().load(symbol="ETHUSD", resolution="1m")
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
    print("ETH SWING -- HOLDOUT (ONE SHOT, frozen D14)")
    print("========================================")
    print(f"holdout     : {len(holdout)} candles ({span_days:.1f} days)")
    print(f"dev         : {dev_n} candles NEVER loaded (spent)")
    print(f"capital     : ${BALANCE}")

    result = BacktestRunner(AnalysisService()).run(
        candles=holdout,
        balance=BALANCE,
        symbol="ETHUSD",
        trade_mode="SWING",
    )
    report = result["report"]

    _ck = Path("data/reports/eth_holdout_last_run.json")
    _ck.write_text(json.dumps({
        "report": report,
        "n_trades": len(
            (result.get("result") or {}).get("completed_trades") or []
        ),
        "holdout_candles": len(holdout),
        "span_days": span_days,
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
    net_rs = [
        t["pnl"] / t["risk_amount"]
        for t in (report.get("trade_summaries") or [])
        if t.get("risk_amount")
    ]
    net_r = sum(net_rs) / len(net_rs) if net_rs else None

    boot = bootstrap_expectancy(trades) if trades else {}
    p_le0 = boot.get("prob_expectancy_leq_zero")

    print()
    print("---- frozen-candidate bars (same seven, no tuning) ----")
    rows = [
        ("1 expectancy > 0",
         (net_r > 0) if net_r is not None else None,
         f"{net_r:+.4f}R net" if net_r is not None else "n/a"),
        ("1 P(exp<=0) <= 0.20", p_le0 is not None and p_le0 <= P_LE0_BAR,
         f"{p_le0:.4f}" if p_le0 is not None else "n/a"),
        ("2 PF >= 1.15", pf >= PF_BAR, f"{pf:.4f}"),
        ("3 fee share <= 25%", fee_share <= FEE_SHARE_BAR,
         f"{fee_share:.1%}"),
        ("4 freq 1.0-3.0 /day",
         FREQ_TARGET[0] <= per_day <= FREQ_TARGET[1],
         f"{per_day:.2f}/day"),
        ("5 drawdown <= 20%", dd_pct <= DD_BAR, f"{dd_pct:.1%}"),
    ]
    verdicts = []
    for label, ok, detail in rows:
        verdicts.append(ok)
        mark = "PASS" if ok else ("----" if ok is None else "FAIL")
        print(f"  {mark}  {label:26s} {detail}")

    print()
    print(f"  trades        : {n}")
    print(f"  win rate      : {report['win_rate']:.1f}%")
    print(f"  net PnL       : {net:+.4f} on ${BALANCE} "
          f"({report['return_percent']:+.2f}%)")
    print(f"  fees / gross  : {fees:.4f} / {gross:.4f}")
    print(f"  max drawdown  : {report['max_drawdown']:.4f} ({dd_pct:.1%})")

    passed = all(v for v in verdicts if v is not None)
    print()
    print("HOLDOUT VERDICT:",
          "PASS -- evidence for paper-trade (step 8)"
          if passed else
          "MISS -- the dev edge did not transfer; NO retuning follows "
          "(pre-registered: there is no unseen data left)")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
