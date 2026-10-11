"""XRP geometry sweep — re-walk the trades the engine EMITTED, at other stops.

WHY THIS EXISTS
---------------
The 2026-10-11 fresh binary exports (fee basis A, list taker 0.05% + 18%
GST, taker/taker) showed the XRP roster earns a thin gross edge that fees
consume:

    SCALP  gross expectancy +0.046R   fees 0.196R/trade  -> net -0.15R
    SWING  gross expectancy +0.566R   fees 0.130R/trade  -> net +0.44R

Every emitted stop ALREADY clears the 0.472% fee wall (0 of 81 trades sit
below it), so the loss is NOT a sub-wall-stop problem. The remaining
levers are the stop/target geometry itself and the hold horizon.

The duration split, which both modes agree on, is the strongest signal in
the ledger:

    resolve < 2h   -> losers (SWING 0-33% WR, SCALP 14% WR)
    held    > 8h   -> winners (SWING 72.7%, SCALP 83.3%)

That is the fingerprint of stops that are too tight for XRP's 1m noise:
the position is stopped out on noise before the move develops.

WHAT THIS MEASURES (and what it deliberately does NOT assume)
-------------------------------------------------------------
The FVG S-3 work (tools/fvg_stop_width_scan.py) recorded the trap: a
PROPORTIONAL widening moves the target out with the stop, so the same
setup is asked for a 3x-further move and fewer arrive — win rate FALLS as
the toll falls, and the net effect must be measured, never assumed flat.

So this tool re-walks each REAL trade from its actual entry, under a grid
of stop multipliers x payoff targets, and reports the win rate and net R
at each cell. Two target conventions are kept separate because they answer
different questions:

    HELD   target stays at the engine's original PRICE. The payoff ratio
           improves as the stop widens. This is "keep the target, let the
           stop breathe" — S-3's option 2.
    SCALED target moves to keep the same R-multiple of the NEW risk. This
           is the proportional widening S-3 warns loses win rate.

FEES are the real list-tier taker round trip (0.118%), charged on notional,
and converted to R against each cell's risk. A trade that resolves neither
stop nor target inside the horizon is marked at the last close (the same
convention the engine's open-trade handling uses).

Read-only. No export, no experiment registration.

Usage:
    python -X utf8 -m tools.xrp_geometry_sweep --mode SCALP
    python -X utf8 -m tools.xrp_geometry_sweep --mode SWING
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

os.environ.setdefault("AEGIS_QUIET", "1")

from market_data.candle_service import CandleService  # noqa: E402

# Delta list taker, GST-inclusive, both legs (config/instruments.py).
ROUND_TRIP = 0.00059 * 2  # 0.00118

# Stop multipliers applied to the engine's OWN stop distance. 1.0 = as
# emitted. These are FIXED grid points, not fitted to the result.
STOP_MULTS = (1.0, 1.25, 1.5, 2.0, 2.5, 3.0)
# Payoff targets, as a multiple of the (possibly widened) risk.
PAYOFFS = (1.5, 2.0, 2.5, 3.0)

# Bars to walk forward. SCALP trades resolve in minutes-hours; SWING can
# hold overnight. 1440 = one day of 1m candles.
HORIZON = 1440


def _index_candles(candles):
    """time -> position, for mapping opened_at to a walk start."""
    return {int(c["time"]): i for i, c in enumerate(candles)}


def _walk(candles, start_idx, side, entry, stop_dist, target_dist, horizon=HORIZON):
    """Return (outcome, exit_idx). outcome in {'stop','target',None}.

    None means unresolved inside the horizon (caller marks at last close).
    Intra-candle ambiguity: if BOTH stop and target sit inside one candle's
    range, the STOP is taken — the pessimistic, fee-conservative reading,
    matching how the engine's binary exit treats a bar that spans both.
    """
    end = min(start_idx + horizon, len(candles) - 1)
    for j in range(start_idx + 1, end + 1):
        hi = float(candles[j]["high"])
        lo = float(candles[j]["low"])
        if side == "BUY":
            if lo <= entry - stop_dist:
                return "stop", j
            if hi >= entry + target_dist:
                return "target", j
        else:
            if hi >= entry + stop_dist:
                return "stop", j
            if lo <= entry - target_dist:
                return "target", j
    return None, end


def sweep(mode, export_path, horizon=HORIZON, target_mode="scaled"):
    candles = CandleService().load(symbol="XRPUSD", resolution="1m")
    if not candles:
        raise SystemExit("no XRPUSD 1m candles")
    t2i = _index_candles(candles)

    with open(export_path, encoding="utf-8") as fh:
        trades = json.load(fh)["trade_summaries"]

    rows = []
    for t in trades:
        opened = int(t["opened_at"])
        if opened not in t2i:
            continue
        entry = float(t["entry"])
        side = t["side"]
        engine_stop = abs(entry - float(t["stop_loss"]))
        engine_tp = abs(float(t["take_profit"]) - entry)
        if engine_stop <= 0:
            continue
        # notional per 1 lot of risk: fee in R depends on notional/risk.
        # notional = quantity * entry; risk_amount is the $ risk of 1R.
        qty = float(t.get("quantity") or 0.0)
        risk_amount = float(t.get("risk_amount") or 0.0)
        if qty <= 0 or risk_amount <= 0:
            continue
        notional_per_R = (qty * entry) / risk_amount  # notional per 1R of risk
        rows.append({
            "t": t,
            "idx": t2i[opened],
            "side": side,
            "entry": entry,
            "engine_stop": engine_stop,
            "engine_tp": engine_tp,
            "notional_per_R": notional_per_R,
            "orig_pnl": float(t.get("pnl") or 0.0),
            "orig_r": float(t.get("r_multiple") or 0.0),
        })

    results = {}
    for sm in STOP_MULTS:
        for pf in PAYOFFS:
            wr_num = 0
            n = 0
            gross_r = 0.0
            net_r = 0.0
            for r in rows:
                stop_dist = r["engine_stop"] * sm
                if target_mode == "held":
                    # target stays at the engine's original price distance;
                    # the payoff RATIO is therefore stop_dist/engine_stop
                    # times the original, i.e. it IMPROVES as the stop
                    # widens. `pf` is ignored except as a grid label.
                    target_dist = r["engine_tp"]
                else:
                    # proportional: target scales with the new risk (S-3).
                    target_dist = stop_dist * pf
                outcome, _ = _walk(
                    candles, r["idx"], r["side"], r["entry"],
                    stop_dist, target_dist, horizon,
                )
                if outcome is None:
                    # unresolved: mark at horizon close.
                    j = min(r["idx"] + horizon, len(candles) - 1)
                    px = float(candles[j]["close"])
                    move = (px - r["entry"]) if r["side"] == "BUY" else (r["entry"] - px)
                    g = move / stop_dist
                elif outcome == "target":
                    g = target_dist / stop_dist  # realized payoff R
                    wr_num += 1
                else:
                    g = -1.0
                # fee in R: round trip on notional, over this cell's risk.
                fee_r = ROUND_TRIP * r["notional_per_R"] * (stop_dist / r["engine_stop"]) / (stop_dist / r["engine_stop"])
                # notional is fixed (same qty); risk scales with stop_dist.
                fee_r = ROUND_TRIP * (r["notional_per_R"]) / (stop_dist / r["engine_stop"])
                n += 1
                gross_r += g
                net_r += g - fee_r
            results[(sm, pf)] = {
                "n": n,
                "wr": 100.0 * wr_num / n if n else 0.0,
                "gross_r": gross_r / n if n else 0.0,
                "net_r": net_r / n if n else 0.0,
            }
    return results, len(rows)


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", default="SCALP", choices=["SCALP", "SWING"])
    ap.add_argument("--horizon", type=int, default=HORIZON)
    ap.add_argument("--export", default="")
    ap.add_argument("--target", default="scaled", choices=["scaled", "held"],
                    help="scaled = TP x new risk (S-3 proportional case); "
                         "held = TP stays at the engine's original PRICE "
                         "(S-3 option 2: let the stop breathe, don't ask "
                         "for a further move)")
    args = ap.parse_args(argv)

    export = args.export or (
        f"data/backtests/XRPUSD_{args.mode}_latest.json"
    )
    results, n = sweep(args.mode, export, args.horizon, target_mode=args.target)

    print("=" * 72)
    print(f"XRP GEOMETRY SWEEP - {args.mode}  (n={n} emitted trades re-walked)")
    print("=" * 72)
    print(f"fees: list taker round trip {ROUND_TRIP:.5f} on notional, "
          f"charged against each cell's risk")
    if args.target == "held":
        print("target HELD at the engine's original PRICE (payoff ratio "
              "improves as stop widens)\n")
    else:
        print("target = payoff x NEW risk (proportional widening - the S-3 case)\n")
    print(f"  {'stop\\payoff':>12}" + "".join(f"{pf:>10.1f}R" for pf in PAYOFFS))
    for sm in STOP_MULTS:
        cells = []
        for pf in PAYOFFS:
            r = results[(sm, pf)]
            cells.append(f"{r['net_r']:+10.3f}")
        print(f"  {sm:>12.2f}" + "".join(cells))
    print("\n  (cell = mean NET R per trade; win rate below)\n")
    print(f"  {'stop\\payoff':>12}" + "".join(f"{pf:>10.1f}R" for pf in PAYOFFS))
    for sm in STOP_MULTS:
        cells = []
        for pf in PAYOFFS:
            r = results[(sm, pf)]
            cells.append(f"{r['wr']:9.1f}%")
        print(f"  {sm:>12.2f}" + "".join(cells))

    # highlight best net cell
    best = max(results.items(), key=lambda kv: kv[1]["net_r"])
    (sm, pf), r = best
    print(f"\n  BEST NET: stop x{sm}, payoff {pf}R -> net {r['net_r']:+.3f}R "
          f"WR {r['wr']:.1f}% n={r['n']}")
    # the as-emitted cell for reference
    base = results.get((1.0, 3.0)) or results[(STOP_MULTS[0], PAYOFFS[0])]
    print(f"  as-emitted (stop x1.0, 3R): net {base['net_r']:+.3f}R WR {base['wr']:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
