"""XRP SWING research lab — one measured config per process.

Purpose (2026-10-31, operator order): make XRP SWING reach a real-money
runnable cell — target >=75% win rate, positive expectancy, fee share
<=25%, higher frequency — by iterating EXIT GEOMETRY and FILTERS on a
fixed window, and only then scaling the window 10d -> 50d -> 100d -> 1y.

Why geometry first: at the mode default the target is 2.5R, so the
break-even win rate is 28.6% and the measured cells sit near 35%. No
filter can turn a 2.5R cell into a 75% cell — the win rate is set by the
target/stop RATIO. This tool therefore sweeps AEGIS_SWING_TP_R_<SYM> and
AEGIS_SWING_STOP_ATR_MULT_<SYM> (see decision/risk/swing_geometry.py)
together with the admission floor, slots and strategy set.

Usage:
    python -X utf8 -m tools.xrp_swing_lab --days 10 --tp-r 0.55
    python -X utf8 -m tools.xrp_swing_lab --days 10 --tp-r 0.6 --min-conf 60

Every run writes data/reports/xrp_lab_<tag>.json so rounds are
reproducible and comparable.

NOTE: the engine reads its env at import, so all overrides are applied
before backtesting modules are imported (imports are inside main()).
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import statistics
import sys
from pathlib import Path

sys.path.insert(0, ".")

SYMBOL = "XRPUSD"
MODE = "SWING"
DEFAULT_END = "2026-10-28T00:00:00Z"  # leave the live tail out of research


def _parse_end(raw):
    raw = raw.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        return _dt.datetime.fromisoformat(raw).astimezone(_dt.timezone.utc)
    except ValueError:
        return _dt.datetime.strptime(raw, "%Y-%m-%d").replace(
            tzinfo=_dt.timezone.utc
        )


def _build_parser():
    p = argparse.ArgumentParser(description="XRP SWING research round")
    p.add_argument("--days", type=float, default=10.0)
    p.add_argument("--end", default=DEFAULT_END)
    p.add_argument("--balance", type=float, default=100.0)
    p.add_argument("--tp-r", type=float, default=None,
                   help="target as a multiple of risk (AEGIS_SWING_TP_R_XRPUSD)")
    p.add_argument("--stop-mult", type=float, default=None,
                   help="stop = mult x ATR14(15m)")
    p.add_argument("--min-conf", type=float, default=None,
                   help="admission floor (AEGIS_MIN_ENTRY_CONFIDENCE)")
    p.add_argument("--slots", type=int, default=None,
                   help="max simultaneous positions (AEGIS_MAX_OPEN_POSITIONS)")
    p.add_argument("--risk", type=float, default=None,
                   help="per-trade risk fraction (AEGIS_MAX_RISK_PER_TRADE)")
    p.add_argument("--daily-cap", type=float, default=None)
    p.add_argument("--strategies", default=None,
                   help="comma list; replaces the XRP enabled set for this run")
    p.add_argument("--sessions", default=None,
                   help="'none' clears the XRP session gate, or a comma list")
    p.add_argument("--waive-regime-conflict", action="store_true",
                   help="lift the regime-conflict ban (required for any "
                        "mean-reversion round; default-off)")
    p.add_argument("--min-confluence", type=int, default=None,
                   help="directional confluence reasons required (default 2; "
                        "1 is needed for a lone reversion signal to be "
                        "admissible at all)")
    p.add_argument("--min-rr", type=float, default=None,
                   help="minimum risk/reward admitted (AEGIS_MIN_RR)")
    p.add_argument("--good-conf", type=float, default=None,
                   help="SWING GOOD-tier confidence floor (AEGIS_SWING_GOOD_CONF)")
    p.add_argument("--conv-conf", type=float, default=None,
                   help="SWING HIGH CONVICTION confidence floor")
    p.add_argument("--inst-conf", type=float, default=None,
                   help="SWING INSTITUTIONAL confidence floor")
    p.add_argument("--mode-geometry", action="store_true",
                   help="force SWING to use the mode geometry, not strategy levels")
    p.add_argument("--entry-leg", default=None, choices=["taker", "maker", "rest"])
    p.add_argument("--tp-leg", default=None, choices=["taker", "maker"])
    p.add_argument("--sl-leg", default=None, choices=["taker", "maker"])
    p.add_argument("--maker-p", type=float, default=None)
    p.add_argument("--tag", default="run")
    return p


def _apply_env(args):
    """Overrides must exist BEFORE the engine is imported."""
    if args.tp_r is not None:
        os.environ[f"AEGIS_SWING_TP_R_{SYMBOL}"] = str(args.tp_r)
    if args.stop_mult is not None:
        os.environ[f"AEGIS_SWING_STOP_ATR_MULT_{SYMBOL}"] = str(args.stop_mult)
    if args.min_conf is not None:
        os.environ["AEGIS_MIN_ENTRY_CONFIDENCE"] = str(args.min_conf)
    if args.slots is not None:
        os.environ["AEGIS_MAX_OPEN_POSITIONS"] = str(args.slots)
    if args.risk is not None:
        os.environ["AEGIS_MAX_RISK_PER_TRADE"] = str(args.risk)
    if args.daily_cap is not None:
        os.environ["AEGIS_DAILY_LOSS_CAP"] = str(args.daily_cap)
    if args.strategies:
        os.environ["AEGIS_RESEARCH_STRATEGIES"] = args.strategies
    if args.min_rr is not None:
        os.environ["AEGIS_MIN_RR"] = str(args.min_rr)
    if args.min_confluence is not None:
        os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = str(args.min_confluence)
    if args.waive_regime_conflict:
        # Reversion fades the tape, so a mean-reversion signal ALWAYS reads
        # as "Strategy conflicts with market regime" -- a BUY into
        # TRENDING_BEAR is the definition of the edge. Without this the
        # reversion family is inadmissible by construction (rv03-rv06: 257
        # fires, 0 candidates, every one rejected at the regime ban).
        os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
    if args.good_conf is not None:
        os.environ["AEGIS_SWING_GOOD_CONF"] = str(args.good_conf)
    if args.conv_conf is not None:
        os.environ["AEGIS_SWING_CONV_CONF"] = str(args.conv_conf)
    if args.inst_conf is not None:
        os.environ["AEGIS_SWING_INST_CONF"] = str(args.inst_conf)
    if args.mode_geometry:
        os.environ["AEGIS_SWING_MODE_GEOMETRY"] = "1"
    if args.sessions is not None:
        # Presence wins in config.symbol_env, so an EMPTY per-symbol key
        # is how a round declares "no session gate".
        os.environ[f"AEGIS_SESSION_ALLOWLIST_{SYMBOL}"] = (
            "" if args.sessions.lower() in ("none", "all", "") else args.sessions
        )
    if args.entry_leg:
        os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = args.entry_leg
    if args.tp_leg:
        os.environ["AEGIS_TP_EXIT_LEG"] = args.tp_leg
    if args.sl_leg:
        os.environ["AEGIS_SL_EXIT_LEG"] = args.sl_leg
    if args.maker_p is not None:
        os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = str(args.maker_p)


def _rolling_8h_max(opened):
    best = 0
    for i, start in enumerate(opened):
        count = sum(1 for t in opened[i:] if t < start + 8 * 3600)
        best = max(best, count)
    return best


def main(argv=None):
    args = _build_parser().parse_args(argv)
    _apply_env(args)

    # ---- imports AFTER env: engine constants are import-time ----
    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_runner import BacktestRunner
    from market_data.candle_service import CandleService

    end = _parse_end(args.end)
    start = end - _dt.timedelta(days=args.days)
    candles_all = CandleService().load(symbol=SYMBOL, resolution="1m")
    if not candles_all:
        print("NO CANDLES")
        return 2
    candles = [c for c in candles_all
               if start.timestamp() <= c["time"] < end.timestamp()]
    if len(candles) < 300:
        print(f"NOT ENOUGH CANDLES: {len(candles)}")
        return 2
    span_days = max(
        (candles[-1]["time"] - candles[0]["time"]) / 86400.0, 1e-9
    )

    print("=" * 62)
    print(
        f"XRP SWING LAB  {start.strftime('%Y-%m-%d')} -> "
        f"{end.strftime('%Y-%m-%d')}  ({span_days:.1f}d, {len(candles)} 1m candles)"
    )
    print("=" * 62)
    print(f"  tp_r={args.tp_r}  stop_mult={args.stop_mult}  "
          f"min_conf={args.min_conf}  slots={args.slots}  risk={args.risk}")
    print(f"  strategies={args.strategies or '(config default)'}  "
          f"legs={args.entry_leg or 'default'}/{args.tp_leg or 'default'}/"
          f"{args.sl_leg or 'default'}")
    print(f"  min_rr={args.min_rr}  mode_geometry={args.mode_geometry}")
    print(f"  tiers good/conv/inst={args.good_conf}/{args.conv_conf}/{args.inst_conf}")

    runner = BacktestRunner(AnalysisService())
    result = runner.run(
        candles=candles,
        balance=args.balance,
        symbol=SYMBOL,
        trade_mode=MODE,
    )
    report = result["report"]
    trades = (result["result"].get("completed_trades") or [])

    n = report["total_trades"]
    pf = report["profit_factor"]
    net = report["net_pnl"]
    gross = report["gross_pnl"]
    fees = report["total_fees"]
    dd_pct = report["max_drawdown"] / args.balance
    fee_share = (fees / gross) if gross else float("inf")
    per_day = n / span_days
    wins = sum(1 for t in trades if (t.get("pnl") or 0) > 0)
    wr = (100.0 * wins / n) if n else 0.0

    print()
    print("---- outcome ----")
    print(f"  trades      : {n}   ({per_day:.2f}/day)")
    print(f"  win rate    : {wr:.1f}%")
    print(f"  PF          : {pf:.3f}")
    print(f"  net PnL     : {net:+.4f} on ${args.balance} "
          f"({report['return_percent']:+.2f}%)")
    print(f"  fees        : {fees:.4f}  gross {gross:+.4f}  "
          f"share {fee_share:.1%}")
    print(f"  max DD      : {report['max_drawdown']:.4f} ({dd_pct:.1%})")
    print(f"  avg R gross : {report['average_r']:+.4f}")

    r_mults = [t.get("r_multiple") for t in trades
               if t.get("r_multiple") is not None]
    if r_mults:
        w = [r for r in r_mults if r > 0]
        l = [r for r in r_mults if r <= 0]
        print(f"  avg win/loss: {statistics.mean(w) if w else 0:+.3f}R / "
              f"{statistics.mean(l) if l else 0:+.3f}R")
        streak = best = 0
        for r in r_mults:
            streak = streak + 1 if r <= 0 else 0
            best = max(best, streak)
        print(f"  max loss streak: {best}")
        print(f"  rolling 8h max : {_rolling_8h_max([t['opened_at'] for t in trades])}")

    # exit reasons (what actually closed the trades)
    reasons = {}
    for t in trades:
        reasons[t.get("exit_reason") or t.get("status") or "?"] = (
            reasons.get(t.get("exit_reason") or t.get("status") or "?", 0) + 1
        )
    if reasons:
        print("  exits       : " + ", ".join(
            f"{k}={v}" for k, v in sorted(reasons.items(), key=lambda kv: -kv[1])
        ))

    print()
    print("---- per strategy ----")
    # StrategyPerformance.analyze returns a ranked list of [name, stats]
    # pairs; older call sites see a dict. Normalise both without caring
    # which shape this engine version produced.
    perf = result.get("strategy_performance") or {}
    if isinstance(perf, dict):
        perf = list(perf.items())
    rows = []
    for item in perf:
        if isinstance(item, (list, tuple)) and len(item) == 2:
            name, s = item
        elif isinstance(item, dict):
            name = item.get("strategy") or item.get("name") or "?"
            s = item
        else:
            continue
        if not isinstance(s, dict):
            continue
        rows.append((str(name), s))
    for name, s in sorted(rows, key=lambda kv: -(kv[1].get("trades") or 0)):
        tn = s.get("trades") or 0
        if not tn:
            continue
        swr = 100.0 * (s.get("wins") or 0) / tn
        print(f"  {name:18s} n={tn:4d}  WR={swr:5.1f}%  "
              f"pnl={s.get('pnl', 0):+8.3f}  r={s.get('r', 0):+7.3f}")

    from decision import decision_engine as _de
    if _de.FUNNEL:
        print()
        print("---- funnel ----")
        for key, value in sorted(_de.FUNNEL.items(), key=lambda kv: -kv[1]):
            print(f"  {value:>7}  {key}")

    out = Path("data/reports") / f"xrp_lab_{args.tag}.json"
    out.write_text(json.dumps({
        "args": vars(args),
        "window": {"start": start.isoformat(), "end": end.isoformat(),
                   "days": span_days, "candles": len(candles)},
        "report": report,
        "win_rate": wr,
        "trades_per_day": per_day,
        "fee_share": fee_share,
        "strategies": result.get("strategy_performance"),
    }, indent=2, default=str), encoding="utf-8")
    print()
    print(f"checkpoint -> {out}")

    ok_wr = wr >= 75.0
    ok_net = net > 0
    ok_pf = pf >= 1.15
    ok_fee = fee_share <= 0.25
    ok_freq = per_day >= 1.0
    print()
    print("---- operator bar ----")
    print(f"  {'PASS' if ok_wr else 'FAIL'}  win rate >= 75%   ({wr:.1f}%)")
    print(f"  {'PASS' if ok_net else 'FAIL'}  net PnL > 0       ({net:+.4f})")
    print(f"  {'PASS' if ok_pf else 'FAIL'}  PF >= 1.15        ({pf:.3f})")
    print(f"  {'PASS' if ok_fee else 'FAIL'}  fee share <= 25%  ({fee_share:.1%})")
    print(f"  {'PASS' if ok_freq else 'FAIL'}  freq >= 1/day     ({per_day:.2f})")
    passed = all((ok_wr, ok_net, ok_pf, ok_fee, ok_freq))
    print()
    print("LAB VERDICT:", "PASS -- scale the window" if passed
          else "FAIL -- iterate")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
