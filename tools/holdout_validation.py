"""Chronological holdout validation of a single strategy's edge.

Why this exists
---------------
`backtesting/fold_walk_forward.py` splits a finished run's COMPLETED
TRADES into folds. That is honest about ordering, but it cannot answer
the question it gets asked: "does this profit factor survive out of
sample?" A full-archive run produces the trades that produced the
PF in the first place, so slicing those same trades is in-sample by
construction. With BTC SWING at n=41, three folds means ~13 trades
each - far too few for a PF to mean anything.

This tool does the real thing: it splits the CANDLE ARCHIVE at a date,
runs the engine on the earlier slice, then runs it again on the later
slice, and compares. The out-of-sample slice contains only bars the
in-sample run never saw, so an edge that only exists because of curve
fitting cannot survive it.

Warm-up
-------
Each run needs LOOKBACK_CANDLES of history before its first bar can be
evaluated. The in-sample slice is scored from that point on; the
out-of-sample slice is given a warm-up prefix from the in-sample era,
which is legitimate (past data) and is excluded from its statistics.

Usage
-----
    python -X utf8 -m tools.holdout_validation \
        --symbol BTCUSD --mode SWING --strategy "Donchian Breakout" \
        --split 0.7
"""

import argparse
import contextlib
import io
import json
import time

from backtesting.backtest_engine import LOOKBACK_CANDLES


def _pnl(trade):
    """Net P&L of one completed trade.

    The field is `pnl` (net of entry_fee + exit_fee), NOT `net_pnl`.
    An earlier version of this tool read `net_pnl`, which does not
    exist on a completed trade, so every trade scored 0.0 and the first
    run cheerfully reported "0.000% win rate, net 0.000" on 8 real
    trades. `gross_pnl` exists too but is pre-fee.
    """
    try:
        return float(trade.get("pnl") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _opened_at(trade):
    """Entry timestamp. The field is `opened_at`, not `entry_time`."""
    for key in ("opened_at", "entry_time"):
        value = trade.get(key)
        if value is not None:
            try:
                return float(value)
            except (TypeError, ValueError):
                continue
    return 0.0


def _metrics(trades):
    if not trades:
        return {
            "trades": 0,
            "wins": 0,
            "win_rate": None,
            "profit_factor": None,
            "net_pnl": 0.0,
        }
    values = [_pnl(t) for t in trades]
    wins = [v for v in values if v > 0]
    gross_win = sum(wins)
    gross_loss = abs(sum(v for v in values if v <= 0))
    factor = (gross_win / gross_loss) if gross_loss > 0 else None
    return {
        "trades": len(trades),
        "wins": len(wins),
        "win_rate": round(100.0 * len(wins) / len(trades), 2),
        "profit_factor": None if factor is None else round(factor, 4),
        "net_pnl": round(sum(values), 6),
    }


def _pick(trades, strategy):
    """Trades for one strategy. Match on the BASE name so a per-symbol
    class ('BTC Donchian Breakout') matches the config name."""
    if not strategy:
        return trades
    needle = strategy.strip().lower()
    out = []
    for trade in trades:
        name = str(trade.get("strategy") or "").strip().lower()
        if name == needle or needle in name or name.endswith(needle):
            out.append(trade)
    return out


def _run(candles, symbol, mode, balance):
    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_runner import BacktestRunner
    from core.quiet import quiet_backtest

    sink = io.StringIO()
    with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
        with quiet_backtest():
            engine = BacktestRunner(AnalysisService()).engine
            return engine.run(
                candles=candles,
                balance=balance,
                symbol=symbol,
                trade_mode=mode,
            )


MIN_TRADES_FOR_VERDICT = 30


def _verdict(is_m, oos_m, strategy):
    """A verdict, or an honest refusal to give one.

    The first run of this tool declared "PASS - edge survived out of
    sample" on the strength of TWO out-of-sample trades. A profit factor
    computed from two trades is not a measurement; it is two coin
    flips that happened to land the same way. The power guard below
    exists so the tool cannot be quoted as validation when it has none.
    """
    if not oos_m["trades"]:
        return "INCONCLUSIVE - no out-of-sample trades"
    if oos_m["profit_factor"] is None:
        return "FAIL - out-of-sample took only losses"
    if oos_m["trades"] < MIN_TRADES_FOR_VERDICT:
        return (
            f"INCONCLUSIVE - only {oos_m['trades']} out-of-sample trades "
            f"(need {MIN_TRADES_FOR_VERDICT} for a PF to mean anything); "
            f"direction is {'positive' if oos_m['profit_factor'] >= 1 else 'NEGATIVE'}"
        )
    if oos_m["profit_factor"] < 1.0:
        return "FAIL - in-sample edge did not survive"
    if oos_m["profit_factor"] < is_m["profit_factor"] * 0.6:
        return "WEAK - out-of-sample PF collapsed vs in-sample"
    return "PASS - edge survived out of sample"


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", default="BTCUSD")
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--strategy", default="")
    parser.add_argument("--split", type=float, default=0.7)
    parser.add_argument("--limit", type=int, default=0,
                        help="use only the last N candles (memory)")
    parser.add_argument("--balance", type=float, default=10000.0)
    parser.add_argument("--json", default="")
    args = parser.parse_args(argv)

    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print("no candles")
        return 1
    if args.limit:
        candles = candles[-args.limit:]
    if len(candles) < LOOKBACK_CANDLES * 3:
        print(f"need > {LOOKBACK_CANDLES * 3} candles, have {len(candles)}")
        return 1

    cut = int(len(candles) * args.split)
    in_sample = candles[:cut]
    # Warm-up prefix so the OOS run is not scored on cold indicators.
    oos_warmup = candles[cut - LOOKBACK_CANDLES: cut]
    oos_scored = candles[cut:]

    label = args.strategy or "ALL STRATEGIES"
    print("=" * 68)
    print(f"HOLDOUT  {args.symbol} {args.mode}  |  {label}")
    print("=" * 68)
    print(f"archive      {len(candles)} candles")
    print(f"split        in-sample {len(in_sample)}  "
          f"out-of-sample {len(oos_scored)} (warm-up {len(oos_warmup)})")

    started = time.perf_counter()
    is_result = _run(in_sample, args.symbol, args.mode, args.balance)
    is_trades = _pick(is_result.get("completed_trades") or [], args.strategy)
    print(f"  in-sample  done in {time.perf_counter() - started:.0f}s")

    started = time.perf_counter()
    oos_result = _run(oos_warmup + oos_scored, args.symbol, args.mode,
                      args.balance)
    oos_all = oos_result.get("completed_trades") or []
    # Drop anything opened inside the warm-up prefix: those bars are
    # in-sample territory.
    first_oos = oos_scored[0].get("time")
    oos_trades = [t for t in oos_all if _opened_at(t) >= first_oos]
    oos_trades = _pick(oos_trades, args.strategy)
    print(f"  oos        done in {time.perf_counter() - started:.0f}s")

    is_m = _metrics(is_trades)
    oos_m = _metrics(oos_trades)

    print()
    print(f"{'':22}{'IN-SAMPLE':>14}{'OUT-OF-SAMPLE':>16}")
    for key, label_text in (
        ("trades", "trades"),
        ("win_rate", "win rate %"),
        ("profit_factor", "profit factor"),
        ("net_pnl", "net pnl"),
    ):
        left = is_m[key]
        right = oos_m[key]
        fmt = (lambda v: "-" if v is None else f"{v}")
        if isinstance(left, float):
            fmt = lambda v: "-" if v is None else f"{v:.3f}"
        print(f"  {label_text:20}{fmt(left):>14}{fmt(right):>16}")

    print()
    verdict = _verdict(is_m, oos_m, args.strategy)
    print(f"VERDICT: {verdict}")

    if args.json:
        payload = {
            "symbol": args.symbol,
            "mode": args.mode,
            "strategy": args.strategy,
            "archive_candles": len(candles),
            "split": args.split,
            "in_sample": is_m,
            "out_of_sample": oos_m,
            "verdict": verdict,
        }
        with open(args.json, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
        print(f"wrote {args.json}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
