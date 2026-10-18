"""Short-side geometry sweep + long-only counterfactual.

TWO QUESTIONS, ONE PASS OVER THE SAME DATA
------------------------------------------
1. Is there ANY reachable short geometry that is profitable? The
   2026-10-03 audit found shorts hit their target 17.2% against longs'
   38.7%, at identical configured geometry (median 2.5R both sides),
   with every stop and target on the correct side of entry. So the
   question is not "is the plumbing broken" -- it is "does a different
   shape monetise these same entries?"

2. Would dropping the short side improve net results after fees?

WHY THIS REPLAYS, AND WHY THAT MATTERS
--------------------------------------
A sweep that multiplies stored PnL by a new reward:risk ratio is
arithmetic fiction: for a trade that exited on STOP_LOSS you do not
know whether price reached a wider target first. That single
assumption flips the answer in either direction depending on which
way you guess.

So this delegates to backtesting.geometry_sweep, which re-walks the
real 1m archive forward from each trade's own entry bar and re-derives
the outcome at every grid point. No look-ahead: nothing after the
trade's entry can influence its own result.

THE SELECTION CAVEAT (inherited, and it matters here)
-----------------------------------------------------
The replay scores the entries the CURRENT geometry produced. It
answers "given these entries, which shape monetises them best?" -- NOT
"which shape would have produced different entries". A wider stop
changes which setups fire. Every number here is therefore an UPPER
BOUND on what a full re-run would show, and this tool changes no
thresholds. It ranks shapes; a backtest round confirms.

The `comparable` gate is enforced: a grid point is only ranked if at
least 80% of its trades resolved inside the horizon. The 2026-10-02
sweep found a fake optimum this way (64 of 106 trades unresolved,
scored as losses, producing a cell that looked best precisely because
it had not been given the chance to resolve).

Usage:
    python -X utf8 -m tools.short_geometry_sweep
    python -X utf8 -m tools.short_geometry_sweep --symbols BTCUSD ETHUSD
"""

import argparse
import glob
import json
from collections import defaultdict

from backtesting.geometry_sweep import DEFAULT_HORIZON_BARS, _Series, sweep
# breakeven_win_rate and fee_rate are deliberately NOT imported. An
# earlier version recomputed the break-even win rate per grid point and
# printed it; the sweep already returns it as
# point["breakeven_win_rate"] / point["fee_toll_r"], computed with the
# same policy argument. Recomputing it here meant two sources of truth
# for one number, and a silent disagreement if either ever moved.

# Wider than the default grid. The question here is specifically
# whether a SHORT can reach ANY target, so the target axis has to run
# well past the 2.5R the system currently uses -- if 3R cannot be
# reached, 4R certainly cannot, and the answer is "no" with evidence.
SHORT_GRID = tuple(
    (stop, tp_r)
    for stop in (0.0025, 0.0035, 0.005, 0.0075, 0.010, 0.0150)
    for tp_r in (1.0, 1.5, 2.0, 2.5, 3.0, 4.0, 6.0)
)


def side_of(trade):
    side = str(trade.get("side", "")).upper()
    if side in ("BUY", "LONG"):
        return "LONG"
    if side in ("SELL", "SHORT"):
        return "SHORT"
    return None


def load_trades():
    """Every stored trade row, tagged with its symbol/mode."""
    rows = []
    for path in sorted(glob.glob("data/backtests/output/*/*.json")):
        try:
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        trades = data.get("trade_summaries")
        if not isinstance(trades, list) or not trades:
            continue
        symbol = data.get("symbol") or "?"
        mode = data.get("mode") or "?"
        for trade in trades:
            if not isinstance(trade, dict):
                continue
            if side_of(trade) is None:
                continue
            # The ledger omits symbol on some rows; the sweep needs it
            # to pick the right archive, so stamp the file's symbol on.
            trade.setdefault("symbol", symbol)
            trade.setdefault("mode", mode)
            rows.append(trade)
    return rows


def load_series(symbols):
    from market_data.candle_service import CandleService

    service = CandleService()
    out = {}
    for symbol in symbols:
        candles = service.load(symbol=symbol, resolution="1m")
        if candles:
            out[symbol] = _Series(candles)
            print(f"  {symbol}: {len(candles):,} 1m candles loaded")
        else:
            print(f"  {symbol}: NO ARCHIVE")
    return out


def net_after_fees(trades):
    """Net PnL as the ledger records it (pnl already nets entry+exit
    fees). Returns (net, gross, fees, n)."""
    net = gross = fees = 0.0
    for t in trades:
        net += float(t.get("pnl") or 0.0)
        gross += float(t.get("gross_pnl") or 0.0)
        fees += abs(float(t.get("total_fees") or 0.0))
    return net, gross, fees, len(trades)


def print_point(point, label):
    """The sweep reports in R, not currency.

    `edge_vs_breakeven` is the decisive number: it is the realised win
    rate minus the win rate this exact geometry needs just to cover
    its own fee toll. Positive means the shape pays for itself.
    """
    wr = point.get("win_rate")
    wr_txt = f"{wr * 100:>5.1f}%" if wr is not None else "    -"
    print(f"  {label:<24} n={point.get('trades', 0):>4}  WR {wr_txt}  "
          f"net {point.get('net_avg_r', 0.0):>6.3f}R  "
          f"edge {point.get('edge_vs_breakeven', 0.0) * 100:>6.1f}pp  "
          f"resolved {point.get('resolved_fraction', 0.0) * 100:>5.1f}%")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbols", default="BTCUSD,ETHUSD,SOLUSD,DOGEUSD")
    parser.add_argument("--mode", default="taker",
                        choices=["taker", "maker"],
                        help="fee policy for the replay")
    parser.add_argument("--horizon", type=int, default=DEFAULT_HORIZON_BARS)
    args = parser.parse_args(argv)

    trades = load_trades()
    if not trades:
        print("no stored trades found")
        return 1

    shorts = [t for t in trades if side_of(t) == "SHORT"]
    longs = [t for t in trades if side_of(t) == "LONG"]
    print("=" * 78)
    print("SHORT GEOMETRY SWEEP + LONG-ONLY COUNTERFACTUAL")
    print("=" * 78)
    print(f"\nstored trades: {len(trades)}   LONG {len(longs)}   SHORT {len(shorts)}")

    symbols = sorted({t["symbol"] for t in trades})
    print("\nloading archives:")
    series = load_series(symbols)
    if not series:
        print("no archives available -- cannot replay")
        return 1

    # ---------------- Q1: long-only counterfactual --------------------
    # Answered from the ledger directly, NOT from the replay: dropping
    # the short side does not change what happened to the long trades,
    # so replaying them would be theatre.
    print("\n" + "=" * 78)
    print("Q1. WOULD DROPPING THE SHORT SIDE HELP?  (as traded, ledger PnL)")
    print("=" * 78)
    print(f"{'symbol/mode':<22} {'n':>5} {'WR':>6} {'net':>10} | "
          f"{'LONG n':>6} {'LONG WR':>8} {'LONG net':>10} | {'delta':>9}")
    print("-" * 78)

    buckets = defaultdict(lambda: {"all": [], "long": []})
    for t in trades:
        key = f"{t['symbol']} {t.get('mode', '?')}"
        buckets[key]["all"].append(t)
        if side_of(t) == "LONG":
            buckets[key]["long"].append(t)

    total_all = total_long = 0.0
    for key in sorted(buckets):
        a_net, _, _, a_n = net_after_fees(buckets[key]["all"])
        l_net, _, _, l_n = net_after_fees(buckets[key]["long"])
        a_wins = sum(1 for t in buckets[key]["all"] if float(t.get("pnl") or 0) > 0)
        l_wins = sum(1 for t in buckets[key]["long"] if float(t.get("pnl") or 0) > 0)
        a_wr = a_wins / a_n * 100 if a_n else 0.0
        l_wr = l_wins / l_n * 100 if l_n else 0.0
        total_all += a_net
        total_long += l_net
        print(f"{key:<22} {a_n:>5} {a_wr:>5.1f}% {a_net:>10.2f} | "
              f"{l_n:>6} {l_wr:>7.1f}% {l_net:>10.2f} | {l_net - a_net:>9.2f}")

    print("-" * 78)
    print(f"{'POOLED':<22} {len(trades):>5} {'':>6} {total_all:>10.2f} | "
          f"{len(longs):>6} {'':>7} {total_long:>10.2f} | "
          f"{total_long - total_all:>9.2f}")
    verdict = "YES" if total_long > total_all else "NO"
    print(f"\n   Dropping shorts changes net by {total_long - total_all:+.2f}  ->  "
          f"{verdict}, dropping shorts helps.")
    print("   NOTE: the delta is exactly the shorts' own net, because the long")
    print("   trades are unaffected. This is arithmetic on realised PnL, not a")
    print("   new backtest -- it does NOT model the trades a short-only capital")
    print("   allocation would or would not have taken instead.")

    # ---------------- Q2: the short geometry sweep --------------------
    print("\n" + "=" * 78)
    print("Q2. IS ANY REACHABLE SHORT GEOMETRY PROFITABLE?")
    print("=" * 78)
    print(f"policy={args.mode}  horizon={args.horizon} bars  "
          f"grid={len(SHORT_GRID)} points")

    result = sweep(shorts, series, grid=SHORT_GRID, policy=args.mode,
                   horizon=args.horizon, min_resolved_fraction=0.80)
    points = result.get("comparable_points") or []
    if not points:
        allpts = result.get("points") or []
        print(f"\n  no point reached the 80% resolved gate "
              f"({len(allpts)} points attempted).")
        print("  That itself is the answer: the trades cannot be re-scored")
        print("  reliably, so no geometry can be ranked from this data.")
        return 1

    points.sort(key=lambda p: p.get("net_avg_r", 0.0), reverse=True)
    print(f"\n{len(points)} comparable points (>=80% resolved), best first.")
    print("net is in R per trade after the fee toll. 'edge' is the realised")
    print("win rate minus the break-even win rate for that same geometry:")
    print("positive edge = the shape pays for itself.")
    print("-" * 92)
    for point in points[:15]:
        stop, tp_r = point.get("stop_fraction"), point.get("tp_r")
        print_point(point, f"stop {stop * 100:.2f}% / {tp_r}R")
        print(f"      breakeven WR {point.get('breakeven_win_rate', 0.0) * 100:>5.1f}%   "
              f"fee toll {point.get('fee_toll_r', 0.0):.3f}R   "
              f"wins {point.get('wins', 0)} / losses {point.get('losses', 0)} / "
              f"unresolved {point.get('unresolved', 0)}")

    best = points[0]
    print("-" * 92)
    print(f"\nBEST comparable short geometry: stop "
          f"{best['stop_fraction'] * 100:.2f}% / {best['tp_r']}R  "
          f"net {best.get('net_avg_r', 0.0):+.4f}R  "
          f"edge {best.get('edge_vs_breakeven', 0.0) * 100:+.1f}pp")
    if (best.get("net_avg_r") or 0.0) > 0:
        print("   -> a profitable short shape EXISTS for these entries.")
        print("      Confirm with a full backtest re-run: a wider stop also")
        print("      changes which setups fire, so this is an upper bound.")
    else:
        print(f"   -> NO profitable short shape across {len(points)} comparable")
        print("      points. Widening the target does not rescue it: a wider")
        print("      target is reached LESS often, and the wider stop is paid")
        print("      on every loser.")

    positive = [p for p in points if (p.get("net_avg_r") or 0.0) > 0]
    print(f"\n   points with positive net after fees: {len(positive)} / {len(points)}")

    print("\nper-symbol best short geometry:")
    for symbol in sorted(series):
        sub = [t for t in shorts if t["symbol"] == symbol]
        if len(sub) < 20:
            print(f"  {symbol}: only {len(sub)} shorts, too few to rank")
            continue
        r = sweep(sub, series, grid=SHORT_GRID, policy=args.mode,
                  horizon=args.horizon, min_resolved_fraction=0.80)
        pts = r.get("comparable_points") or []
        if not pts:
            print(f"  {symbol}: no comparable point")
            continue
        pts.sort(key=lambda p: p.get("net_avg_r", 0.0), reverse=True)
        b = pts[0]
        print(f"  {symbol:<9} n={len(sub):>4}  best "
              f"stop {b['stop_fraction'] * 100:.2f}% / {b['tp_r']}R  "
              f"net {b.get('net_avg_r', 0.0):+.4f}R  "
              f"edge {b.get('edge_vs_breakeven', 0.0) * 100:+.1f}pp")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
