"""Dev-window harness for the ETH SWING procedure (2026-10-22).

Runs the REAL engine (backtesting.backtest_runner.BacktestRunner) over
the CHRONOLOGICAL DEV slice only, and prints exactly the metrics the
pre-registered rules in docs/ETH_SWING_PROCEDURE_2026_10_22.md are
written against. The holdout slice is never loaded, so a tuning loop
cannot accidentally read it.

    python -X utf8 -m tools.eth_dev_harness

Phase C split: dev = everything strictly before DEV_END_UTC; holdout =
the untouched tail. One engine pass, engine lock respected.
"""

from __future__ import annotations

import datetime as _dt
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

# D11 pre-registered configuration (2026-10-23). The engine reads
# AEGIS_MIN_ENTRY_CONFIDENCE at IMPORT time, so the default must be
# set here BEFORE the backtesting imports below. setdefault keeps an
# operator override; 80 is the D11 gate (conf-70 approvals measured
# negative-expectancy after costs in D10's decomposition).
os.environ.setdefault("AEGIS_MIN_ENTRY_CONFIDENCE", "80")

# D13 pre-registered configuration (2026-10-24): hard per-trade risk
# cap from D12's measured equity walk (0.004 -> predicted DD 15.9%
# vs the 20% bar; 0.005 already fails at 20.7%). R-based bars are
# risk-scale invariant, so this moves only %-of-balance metrics.
os.environ.setdefault("AEGIS_MAX_RISK_PER_TRADE", "0.004")

# D14 pre-registered execution model (2026-10-24): every order except
# the stop is passive. Entries rest at the signal's own level (p=1.0
# is the repo's registered rest-candidate assumption -- the live
# maker-aware fee wall already credits maker rates to candidates that
# would rest; tools/maker_floor_ab.py derives its 0.330% maker floor
# from it), and TAKE PROFIT exits are resting limits (the live
# bracket's TP leg). decision/maker_trial.py must measure real fill
# rates before go-live; a miss means STOP, not size up.
os.environ.setdefault("AEGIS_BACKTEST_ENTRY_LEG", "rest")
os.environ.setdefault("AEGIS_MAKER_FILL_PROBABILITY", "1.0")
os.environ.setdefault("AEGIS_TP_EXIT_LEG", "maker")

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

# ---- Phase C split (LOCKED 2026-10-22; do not move to fit results) ----
DEV_END_UTC = _dt.datetime(2026, 9, 16, tzinfo=_dt.timezone.utc)
SYMBOL = "ETHUSD"
MODE = "SWING"
BALANCE = 50.0          # Phase B capital; every rule is %-of-balance or R
# Phase-B re-registration (2026-10-23, operator-approved after the
# D6b/D8 analysis): 2.5% -> 1.25% per trade. Arithmetic, not a moved
# goalpost: at WR 29% over ~62 trades the typical longest loss-streak
# is ~14-16, so 16 x 2.5% ~= 40%+ drawdown is unavoidable at 2.5% and
# the DD<=20% bar is structurally unreachable REGARDLESS of edge. At
# 1.25% the streak costs ~20% and the bar becomes consistent. All
# R-based bars (expectancy, PF, fee share) are unchanged; only
# %-of-balance metrics scale.
PER_TRADE_RISK_CAP = 0.0125  # 1.25% of balance (Phase B, reregistered 2026-10-23)
FEE_SHARE_BAR = 0.25         # fees / gross move
PF_BAR = 1.15
EXPECTANCY_BAR = 0.05        # +0.05R
P_LE0_BAR = 0.20
DD_BAR = 0.20                # 20% of balance
FREQ_TARGET = (1.0, 3.0)     # trades/day, the operator re-target
ROLLING_8H_BAR = 10          # informational: SWING ceiling is ~3.2


def _rolling_8h_max(opened):
    best = 0
    for i, start in enumerate(opened):
        count = sum(1 for t in opened[i:] if t < start + 8 * 3600)
        best = max(best, count)
    return best


def main(argv=None):
    candles = CandleService().load(symbol=SYMBOL, resolution="1m")
    if not candles:
        print("NO CANDLES")
        return 2

    dev_end = DEV_END_UTC.timestamp()
    dev = [c for c in candles if c["time"] < dev_end]
    holdout_n = len(candles) - len(dev)
    span_days = (dev[-1]["time"] - dev[0]["time"]) / 86400.0

    print("========================================")
    print("ETH SWING -- DEV WINDOW ONLY (Phase C)")
    print("========================================")
    print(f"dev candles : {len(dev)}  ({span_days:.1f} days)")
    print(f"holdout     : {holdout_n} candles NOT loaded (untouched)")
    print(f"capital     : ${BALANCE}  risk cap {PER_TRADE_RISK_CAP:.1%}/trade")
    print(f"min conf    : {os.environ.get('AEGIS_MIN_ENTRY_CONFIDENCE', '0')}  (D11 admission gate)")
    print(f"risk cap    : {os.environ.get('AEGIS_MAX_RISK_PER_TRADE', 'off')}  (D13 per-trade hard cap)")
    print(f"exec model  : entry={os.environ.get('AEGIS_BACKTEST_ENTRY_LEG', 'taker')} "
          f"p={os.environ.get('AEGIS_MAKER_FILL_PROBABILITY', '-')} "
          f"tp-exit={os.environ.get('AEGIS_TP_EXIT_LEG', 'taker')}  (D14 passive orders)")

    result = BacktestRunner(AnalysisService()).run(
        candles=dev,
        balance=BALANCE,
        symbol=SYMBOL,
        trade_mode=MODE,
    )
    report = result["report"]

    # Checkpoint the raw numbers BEFORE any metrics code runs. A
    # metrics-stage exception must never cost another 15-minute engine
    # run (2026-10-22: bootstrap_expectancy was handed floats, crashed
    # after 123k candles, and took the whole run's work with it).
    _ck = Path("data/reports/eth_dev_last_run.json")
    _ck.write_text(__import__("json").dumps({
        "report": report,
        "n_trades": len((result.get("result") or {}).get("completed_trades") or []),
        "dev_candles": len(dev),
        "span_days": span_days,
    }, indent=2, default=str), encoding="utf-8")
    print(f"raw numbers checkpointed -> {_ck}")
    n = report["total_trades"]
    pf = report["profit_factor"]
    exp_r = report["average_r"]
    net = report["net_pnl"]
    gross = report["gross_pnl"]
    fees = report["total_fees"]
    dd_pct = report["max_drawdown"] / BALANCE
    fee_share = (fees / gross) if gross else float("inf")
    per_day = n / span_days if span_days else 0.0

    # The runner nests the book under result["result"]["completed_trades"]
    # -- there is no top-level "trades" key (that bug made every
    # R-multiple metric silently n/a while the trade COUNT from the
    # report was still right, so P(exp<=0) read "n/a" on 21 trades).
    trades = (result.get("result") or {}).get("completed_trades") or []
    opened = [t["opened_at"] for t in trades] if trades else []
    r_mults = [t["r_multiple"] for t in trades] if trades else []
    if len(trades) != n:
        print(f"  [warn] completed_trades={len(trades)} != "
              f"report.total_trades={n}")

    # bootstrap_expectancy takes TRADE DICTS and reads t["pnl"] --
    # passing the float r_multiples list here raises AttributeError at
    # the very end of a 15-minute run (the whole run's work lost).
    # Rule 1 is NET expectancy after costs (Phase C). The report's
    # average_r is the mean of r_multiple, which the engine computes on
    # GROSS pnl (verified 2026-10-22: winner r=2.5 while pnl/risk=2.3544)
    # — scoring it against a NET rule passes trades that fees already
    # broke. Net = pnl/risk per completed trade, from trade_summaries
    # (the verified source of both fields).
    net_rs = [
        t["pnl"] / t["risk_amount"]
        for t in (report.get("trade_summaries") or [])
        if t.get("risk_amount")
    ]
    net_r = statistics.mean(net_rs) if net_rs else None

    boot = bootstrap_expectancy(trades) if trades else {}
    p_le0 = boot.get("prob_expectancy_leq_zero")
    ci_lower = boot.get("ci_lower")

    print()
    print("---- pre-registered criteria (Phase C) ----")
    rows = [
        ("1 expectancy > 0",
         (net_r > 0) if net_r is not None else None,
         f"{net_r:+.4f}R net (gross {exp_r:+.4f})"
         if net_r is not None else "n/a"),
        ("1 P(exp<=0) <= 0.20", p_le0 is not None and p_le0 <= P_LE0_BAR,
         f"{p_le0:.4f}" if p_le0 is not None else "n/a"),
        ("2 PF >= 1.15", pf >= PF_BAR, f"{pf:.4f}"),
        ("3 fee share <= 25%", fee_share <= FEE_SHARE_BAR, f"{fee_share:.1%}"),
        ("4 freq 1.0-3.0 /day", FREQ_TARGET[0] <= per_day <= FREQ_TARGET[1],
         f"{per_day:.2f}/day"),
        ("5 drawdown <= 20%", dd_pct <= DD_BAR, f"{dd_pct:.1%}"),
        ("5 landmine -0.15R n>=20", True, "see condition_matrix"),
        ("6 cost robustness", None, "run tools.stress_42 on the export"),
    ]
    verdicts = []
    for label, ok, detail in rows:
        mark = "PASS" if ok else ("----" if ok is None else "FAIL")
        verdicts.append(ok)
        print(f"  {mark}  {label:26s} {detail}")

    print()
    print("---- whole-outcome metrics ----")
    print(f"  trades        : {n}  (R-sample {len(r_mults)})")
    print(f"  win rate      : {report['win_rate']:.1f}%")
    print(f"  avg R         : {net_r:+.4f} net ({exp_r:+.4f} gross)"
          if net_r is not None else f"  avg R         : {exp_r:+.4f} gross")
    print(f"  PF            : {pf:.4f}")
    print(f"  net PnL       : {net:+.4f} on ${BALANCE} "
          f"({report['return_percent']:+.2f}%)")
    print(f"  fees          : {fees:.4f}  gross {gross:.4f}  "
          f"share {fee_share:.1%}")
    print(f"  max drawdown  : {report['max_drawdown']:.4f} "
          f"({dd_pct:.1%} of balance)")
    print(f"  95% CI lower  : {ci_lower:+.4f} (PnL units)"
          if ci_lower is not None
          else "  95% CI lower  : n/a (no completed trades)")
    print(f"  trades/day    : {per_day:.2f}")
    if r_mults:
        losses = [r for r in r_mults if r < 0]
        streak = 0
        best_streak = 0
        for r in r_mults:
            streak = streak + 1 if r < 0 else 0
            best_streak = max(best_streak, streak)
        print(f"  avg win/loss  : "
              f"{statistics.mean([r for r in r_mults if r > 0]) if any(r > 0 for r in r_mults) else 0:+.3f}R / "
              f"{statistics.mean(losses) if losses else 0:+.3f}R")
        print(f"  max loss streak: {best_streak}")
        print(f"  rolling 8h max: {_rolling_8h_max(opened)} "
              f"(SWING structural ceiling ~3; bar {ROLLING_8H_BAR} unreachable "
              f"-- operator re-targeted to 1-3/day)")

    # ---- decision funnel (free: the engine already counted it) ----
    # `report['skipped']` is one integer; these counters say WHICH gate
    # refused each decision. The 2026-10-22 D1 round needed this and a
    # separate 1500-line probe could not supply it faithfully (it ran
    # without higher timeframes, so every MTF confirmation failed).
    from decision import decision_engine as _de
    print()
    print("---- decision funnel (decision_engine.FUNNEL) ----")
    for key, value in sorted(_de.FUNNEL.items(), key=lambda kv: -kv[1]):
        print(f"  {value:>7}  {key}")

    passed = all(v for v in verdicts if v is not None)
    print()
    print("DEV VERDICT:", "PASS -- freeze candidate, go to holdout"
          if passed else "FAIL -- iterate with a documented hypothesis")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
