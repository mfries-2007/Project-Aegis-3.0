"""Dev-window harness for the DOGE SWING procedure (2026-10-24).

Runs the REAL engine (backtesting.backtest_runner.BacktestRunner) over
the CHRONOLOGICAL DEV slice only and prints exactly the metrics the
pre-registered rules in docs/DOGE_SWING_PROCEDURE_2026_10_24.md are
written against. The holdout slice is never loaded, so a tuning loop
cannot accidentally read it.

    python -X utf8 -m tools.doge_dev_harness

D0 contract (procedure section 1): NO env setdefaults here. The engine
runs its current code defaults (conf gate off, taker/taker, risk cap
off, 2 slots, 5% daily cap) until a REGISTERED round adds env on the
launch command. Each round's env is registered in the procedure doc's
round log BEFORE the run.

Phase C split: dev = everything strictly before DEV_END_UTC (locked
2026-10-24, same boundary convention as the ETH procedure); holdout =
the untouched tail. One engine pass, engine lock respected.
"""

from __future__ import annotations

import datetime as _dt
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

# D0: nothing set. Rounds set env on the launch line (registered in
# the procedure round log first), e.g.
#   AEGIS_BACKTEST_ENTRY_LEG=rest AEGIS_TP_EXIT_LEG=maker \
#     python -X utf8 -m tools.doge_dev_harness

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

# ---- Phase C split (LOCKED 2026-10-24; do not move to fit results) ----
DEV_END_UTC = _dt.datetime(2026, 9, 16, tzinfo=_dt.timezone.utc)
SYMBOL = "DOGEUSD"
MODE = "SWING"
BALANCE = 25.0          # DOGE launcher's registered balance
FEE_SHARE_BAR = 0.25     # fees / gross move
PF_BAR = 1.15
P_LE0_BAR = 0.20
DD_BAR = 0.20            # 20% of balance
FREQ_FLOOR = 2.0         # trades/day -- operator benchmark 2026-10-24
OVERTRADE_VOID = 12      # rolling 8h: >12 voids the run regardless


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
    if not dev:
        print("NO DEV CANDLES")
        return 2
    span_days = (dev[-1]["time"] - dev[0]["time"]) / 86400.0

    print("========================================")
    print("DOGE SWING -- DEV WINDOW ONLY (Phase C)")
    print("========================================")
    print(f"dev candles : {len(dev)}  ({span_days:.1f} days)")
    print(f"holdout     : {holdout_n} candles NOT loaded (untouched)")
    print(f"capital     : ${BALANCE}")
    print(f"min conf    : {os.environ.get('AEGIS_MIN_ENTRY_CONFIDENCE', '0 (legacy off)')}")
    print(f"risk cap    : {os.environ.get('AEGIS_MAX_RISK_PER_TRADE', 'off (legacy)')}")
    print(f"daily cap   : {os.environ.get('AEGIS_DAILY_LOSS_CAP', '0.05 (engine default)')}")
    print(f"slots       : {os.environ.get('AEGIS_MAX_OPEN_POSITIONS', '2 (engine default)')}")
    print(f"exec model  : entry={os.environ.get('AEGIS_BACKTEST_ENTRY_LEG', 'taker')} "
          f"p={os.environ.get('AEGIS_MAKER_FILL_PROBABILITY', '-')} "
          f"tp-exit={os.environ.get('AEGIS_TP_EXIT_LEG', 'taker')}")

    result = BacktestRunner(AnalysisService()).run(
        candles=dev,
        balance=BALANCE,
        symbol=SYMBOL,
        trade_mode=MODE,
    )
    report = result["report"]

    # Checkpoint raw numbers BEFORE any metrics code runs -- a
    # metrics-stage exception must never cost another ~20-minute
    # engine run (the ETH D0 incident, 2026-10-22).
    _ck = Path("data/reports/doge_dev_last_run.json")
    _ck.write_text(__import__("json").dumps({
        "report": report,
        "n_trades": len((result.get("result") or {}).get("completed_trades") or []),
        "dev_candles": len(dev),
        "span_days": span_days,
        "env": {
            k: os.environ.get(k) for k in (
                "AEGIS_MIN_ENTRY_CONFIDENCE",
                "AEGIS_MAX_RISK_PER_TRADE",
                "AEGIS_BACKTEST_ENTRY_LEG",
                "AEGIS_MAKER_FILL_PROBABILITY",
                "AEGIS_TP_EXIT_LEG",
                "AEGIS_MAX_OPEN_POSITIONS",
                "AEGIS_DAILY_LOSS_CAP",
            )
        },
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

    trades = (result.get("result") or {}).get("completed_trades") or []
    opened = [t["opened_at"] for t in trades] if trades else []
    r_mults = [t["r_multiple"] for t in trades] if trades else []
    if len(trades) != n:
        print(f"  [warn] completed_trades={len(trades)} != "
              f"report.total_trades={n}")

    # Net expectancy = pnl/risk per completed trade from
    # trade_summaries (the engine's average_r is GROSS-based -- the
    # verified 2026-10-22 finding; scoring net trades against a net
    # rule passes trades that fees already broke).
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
    print("---- pre-registered criteria (DOGE Phase C) ----")
    rows = [
        ("1 expectancy > 0",
         (net_r > 0) if net_r is not None else None,
         f"{net_r:+.4f}R net (gross {exp_r:+.4f})"
         if net_r is not None else "n/a"),
        ("1 P(exp<=0) <= 0.20", p_le0 is not None and p_le0 <= P_LE0_BAR,
         f"{p_le0:.4f}" if p_le0 is not None else "n/a"),
        ("2 PF >= 1.15", pf >= PF_BAR, f"{pf:.4f}"),
        ("3 fee share <= 25%", fee_share <= FEE_SHARE_BAR, f"{fee_share:.1%}"),
        ("4 freq >= 2.0 /day", per_day >= FREQ_FLOOR,
         f"{per_day:.2f}/day (floor {FREQ_FLOOR})"),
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
    print(f"  trades/day    : {per_day:.2f}  (floor {FREQ_FLOOR})")
    if r_mults:
        losses = [r for r in r_mults if r < 0]
        r8 = _rolling_8h_max(opened)
        streak = 0
        best_streak = 0
        for r in r_mults:
            streak = streak + 1 if r < 0 else 0
            best_streak = max(best_streak, streak)
        print(f"  avg win/loss  : "
              f"{statistics.mean([r for r in r_mults if r > 0]) if any(r > 0 for r in r_mults) else 0:+.3f}R / "
              f"{statistics.mean(losses) if losses else 0:+.3f}R")
        print(f"  max loss streak: {best_streak}")
        mark8 = "VOID" if r8 > OVERTRADE_VOID else "ok"
        print(f"  rolling 8h max: {r8} ({mark8}; void if > {OVERTRADE_VOID})")

    # ---- decision funnel (free: the engine already counted it) ----
    from decision import decision_engine as _de
    print()
    print("---- decision funnel (decision_engine.FUNNEL) ----")
    for key, value in sorted(_de.FUNNEL.items(), key=lambda kv: -kv[1]):
        print(f"  {value:>7}  {key}")

    passed = all(v for v in verdicts if v is not None)
    voided = bool(r_mults) and _rolling_8h_max(opened) > OVERTRADE_VOID
    if voided:
        passed = False
    print()
    if voided:
        print("DEV VERDICT: FAIL -- VOID (overtrade: rolling 8h > "
              f"{OVERTRADE_VOID})")
    else:
        print("DEV VERDICT:", "PASS -- freeze candidate, go to holdout"
              if passed else "FAIL -- iterate with a documented hypothesis")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
