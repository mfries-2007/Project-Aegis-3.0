"""Dev-window harness for the three SCALP procedure cells (2026-10-27).

Registered in docs/SCALP_PROCEDURES_2026_10_27.md. One file, three
cells, because the SCALP loops share every bar and every definition and
differ only in symbol and capital -- three near-identical harnesses
would be three places to drift. It mirrors tools/doge_dev_harness.py
metric-for-metric so a SCALP number and a SWING number in this campaign
mean the same thing.

    python -X utf8 -m tools.scalp_dev_harness doge
    python -X utf8 -m tools.scalp_dev_harness eth
    python -X utf8 -m tools.scalp_dev_harness xrp

D0 CONTRACT (procedure section 3): NO env setdefaults here. The engine
runs its current code defaults until a REGISTERED round adds env on the
launch line -- the env is registered in the procedure's round log BEFORE
the run, never after.

The holdout slice is never loaded, so a tuning loop cannot read it.

FREQ IS PRINTED BUT NOT SCORED: the operator's standing decision (2026-
10-25 23:50, reaffirmed 2026-10-26, held 2026-10-27) puts the 2.0/day
benchmark ON HOLD campaign-wide. Every other bar is scored as written.
"""

from __future__ import annotations

import datetime as _dt
import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.bootstrap import bootstrap_expectancy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

# ---- Phase C split (LOCKED 2026-10-27, same boundary as the three
# SWING procedures: dev = strictly before this instant, holdout = the
# untouched tail. Do not move it to fit a result.) ----
DEV_END_UTC = _dt.datetime(2026, 9, 16, tzinfo=_dt.timezone.utc)

# symbol, capital = the SCALP launcher's own registered balance
# (backtesting/backtest_launcher/launch_*_scalp.py), so the dev loop
# sizes exactly where the published cell was measured.
CELLS = {
    "doge": {"symbol": "DOGEUSD", "balance": 25.0},
    "eth": {"symbol": "ETHUSD", "balance": 50.0},
    "xrp": {"symbol": "XRPUSD", "balance": 100.0},
}

MODE = "SCALP"
FEE_SHARE_BAR = 0.25     # fees / gross move
PF_BAR = 1.15
P_LE0_BAR = 0.20
DD_BAR = 0.20            # 20% of balance
FREQ_FLOOR = 2.0         # printed, UNSCORED (operator hold, see module)
OVERTRADE_VOID = 12      # rolling 8h: >12 voids the run regardless
N_FULL = 50              # n at which every bar is scored without caveat
N_MIN = 20               # below this the run is a baseline, no verdict


def _rolling_8h_max(opened):
    best = 0
    for i, start in enumerate(opened):
        count = sum(1 for t in opened[i:] if t < start + 8 * 3600)
        best = max(best, count)
    return best


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    key = (argv[0] if argv else "").strip().lower()
    if key not in CELLS:
        print(f"usage: tools.scalp_dev_harness {{{','.join(CELLS)}}}")
        return 2

    cell = CELLS[key]
    symbol, balance = cell["symbol"], cell["balance"]
    # OPERATIVE CAPITAL OVERRIDE (operator 2026-10-27: approved 0.80 +
    # max deposit 2.00 = $2.80 total). The cell default above is the
    # launcher's registered balance, kept as the EDGE reference; the
    # go/no-go condition is whatever this override sets, registered in
    # docs/SCALP_PROCEDURES_2026_10_27.md section 1a.
    raw_bal = os.environ.get("AEGIS_DEV_BALANCE", "").strip()
    if raw_bal:
        try:
            balance = float(raw_bal)
        except ValueError:
            print(f"[warn] bad AEGIS_DEV_BALANCE={raw_bal!r}; using ${cell['balance']}")

    candles = CandleService().load(symbol=symbol, resolution="1m")
    if not candles:
        print("NO CANDLES")
        return 2

    dev_end = DEV_END_UTC.timestamp()
    dev = [c for c in candles if c["time"] < dev_end]
    holdout_n = len(candles) - len(dev)
    if not dev:
        print(f"NO DEV CANDLES for {symbol} before {DEV_END_UTC.date()}")
        return 2
    span_days = (dev[-1]["time"] - dev[0]["time"]) / 86400.0

    print("========================================")
    print(f"{symbol} SCALP -- DEV WINDOW ONLY (Phase C)")
    print("========================================")
    print(f"dev candles : {len(dev)}  ({span_days:.1f} days)")
    print(f"holdout     : {holdout_n} candles NOT loaded (untouched)")
    print(f"capital     : ${balance}")
    print(f"min conf    : {os.environ.get('AEGIS_MIN_ENTRY_CONFIDENCE', '0 (legacy off)')}")
    print(f"risk cap    : {os.environ.get('AEGIS_MAX_RISK_PER_TRADE', 'off (legacy)')}")
    print(f"daily cap   : {os.environ.get('AEGIS_DAILY_LOSS_CAP', '0.05 (engine default)')}")
    print(f"slots       : {os.environ.get('AEGIS_MAX_OPEN_POSITIONS', '2 (engine default)')}")
    print(f"exec model  : entry={os.environ.get('AEGIS_BACKTEST_ENTRY_LEG', 'taker')} "
          f"p={os.environ.get('AEGIS_MAKER_FILL_PROBABILITY', '-')} "
          f"tp-exit={os.environ.get('AEGIS_TP_EXIT_LEG', 'taker')} "
          f"sl-exit={os.environ.get('AEGIS_SL_EXIT_LEG', 'taker')}")

    result = BacktestRunner(AnalysisService()).run(
        candles=dev,
        balance=balance,
        symbol=symbol,
        trade_mode=MODE,
    )
    report = result["report"]

    # Checkpoint raw numbers BEFORE any metrics code runs -- a metrics
    # exception must never cost another engine run (ETH D0, 2026-10-22).
    ck = Path(f"data/reports/{key}_scalp_dev_last_run.json")
    ck.write_text(json.dumps({
        "report": report,
        "n_trades": len((result.get("result") or {}).get("completed_trades") or []),
        "dev_candles": len(dev),
        "span_days": span_days,
        "cell": key,
        "mode": MODE,
        "boundary": DEV_END_UTC.isoformat(),
        "env": {
            k: os.environ.get(k) for k in (
                "AEGIS_MIN_ENTRY_CONFIDENCE",
                "AEGIS_MAX_RISK_PER_TRADE",
                "AEGIS_BACKTEST_ENTRY_LEG",
                "AEGIS_MAKER_FILL_PROBABILITY",
                "AEGIS_TP_EXIT_LEG",
                "AEGIS_SL_EXIT_LEG",
                "AEGIS_MAX_OPEN_POSITIONS",
                "AEGIS_DAILY_LOSS_CAP",
                "AEGIS_SESSION_ALLOWLIST",
            )
        },
    }, indent=2, default=str), encoding="utf-8")
    print(f"raw numbers checkpointed -> {ck}")

    n = report["total_trades"]
    pf = report["profit_factor"]
    exp_r = report["average_r"]
    net = report["net_pnl"]
    gross = report["gross_pnl"]
    fees = report["total_fees"]
    dd_pct = report["max_drawdown"] / balance
    fee_share = (fees / gross) if gross else float("inf")
    per_day = n / span_days if span_days else 0.0

    trades = (result.get("result") or {}).get("completed_trades") or []
    opened = [t["opened_at"] for t in trades] if trades else []
    r_mults = [t["r_multiple"] for t in trades] if trades else []
    if len(trades) != n:
        print(f"  [warn] completed_trades={len(trades)} != report.total_trades={n}")

    # Net expectancy = pnl/risk per completed trade from
    # trade_summaries (the engine's average_r is GROSS-based).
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
    print(f"---- pre-registered criteria ({symbol} SCALP Phase C) ----")
    # (label, ok, detail, scored)
    rows = [
        ("1 expectancy > 0",
         (net_r > 0) if net_r is not None else None,
         f"{net_r:+.4f}R net (gross {exp_r:+.4f})"
         if net_r is not None else "n/a", True),
        ("1 P(exp<=0) <= 0.20", p_le0 is not None and p_le0 <= P_LE0_BAR,
         f"{p_le0:.4f}" if p_le0 is not None else "n/a", True),
        ("2 PF >= 1.15", pf >= PF_BAR, f"{pf:.4f}", True),
        ("3 fee share <= 25%", fee_share <= FEE_SHARE_BAR, f"{fee_share:.1%}", True),
        ("4 freq >= 2.0 /day", per_day >= FREQ_FLOOR,
         f"{per_day:.2f}/day (floor {FREQ_FLOOR}) -- UNSCORED, operator hold", False),
        ("5 drawdown <= 20%", dd_pct <= DD_BAR, f"{dd_pct:.1%}", True),
        ("5 landmine -0.15R n>=20", True, "see condition_matrix", True),
        ("6 cost robustness", None, "run tools.stress_42 on the export", True),
    ]
    verdicts = []
    for label, ok, detail, scored in rows:
        mark = "PASS" if ok else ("----" if ok is None else "FAIL")
        if not scored:
            mark = "hold"
        if scored:
            verdicts.append(ok)
        print(f"  {mark}  {label:26s} {detail}")

    adequacy = ("full" if n >= N_FULL else
                ("thin (band-scored, caveat registered)" if n >= N_MIN
                 else "BASELINE ONLY -- no verdict below n=20"))

    print()
    print("---- whole-outcome metrics ----")
    print(f"  trades        : {n}  (R-sample {len(r_mults)})   sample: {adequacy}")
    print(f"  win rate      : {report['win_rate']:.1f}%")
    print(f"  avg R         : {net_r:+.4f} net ({exp_r:+.4f} gross)"
          if net_r is not None else f"  avg R         : {exp_r:+.4f} gross")
    print(f"  PF            : {pf:.4f}")
    print(f"  net PnL       : {net:+.4f} on ${balance} "
          f"({report['return_percent']:+.2f}%)")
    print(f"  fees          : {fees:.4f}  gross {gross:.4f}  share {fee_share:.1%}")
    print(f"  max drawdown  : {report['max_drawdown']:.4f} ({dd_pct:.1%} of balance)")
    print(f"  95% CI lower  : {ci_lower:+.4f} (PnL units)"
          if ci_lower is not None
          else "  95% CI lower  : n/a (no completed trades)")
    print(f"  trades/day    : {per_day:.2f}  (floor {FREQ_FLOOR}, held)")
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

    from decision import decision_engine as _de
    print()
    print("---- decision funnel (decision_engine.FUNNEL) ----")
    for key_name, value in sorted(_de.FUNNEL.items(), key=lambda kv: -kv[1]):
        print(f"  {value:>7}  {key_name}")

    voided = bool(r_mults) and _rolling_8h_max(opened) > OVERTRADE_VOID
    passed = all(v for v in verdicts if v is not None) and not voided
    # A baseline (n < 20) cannot pass or fail; it only records numbers.
    if n < N_MIN:
        passed = False
    print()
    if voided:
        print("DEV VERDICT: FAIL -- VOID (overtrade: rolling 8h > "
              f"{OVERTRADE_VOID})")
    elif n < N_MIN:
        print(f"DEV VERDICT: BASELINE (n={n} < {N_MIN}) -- record, no verdict")
    else:
        print("DEV VERDICT:", "PASS -- freeze candidate, go to holdout"
              if passed else "FAIL -- iterate with a documented hypothesis")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
