"""Target geometry sweep — can any exit shape hit 70% WR at <10% fee share?

THE QUESTION
------------
The operator's bar (2026-10-12) is **100+ labeled rows a week at 70%+
win rate with fee share under 10%**. Measured against the current
exports, zero cells clear all three: the best win rate on the board is
43.9% (XRPUSD SWING) and the best fee share is 7.0% (same cell) — so
the two metrics are individually reachable and *jointly* unknown.

This tool answers the joint question from real price paths instead of
from a formula.

THE TWO CONSTRAINTS, EXPRESSED IN THE SAME UNITS
-------------------------------------------------
Let ``s`` = stop as a fraction of entry price, ``t`` = target in R,
``p`` = win rate, ``f`` = round-trip fee rate as a fraction of notional.

* **Fee share < 10%** means fees are under a tenth of the move you
  captured. Capture per trade is ``p * t`` R, and one R is ``s`` of
  price, so the captured move is ``p * t * s`` of price:

      fee_share = f / (p * t * s)   ->   need  p * t * s  >  10 * f

  At list taker/taker (f = 0.118%), that is a captured move above
  **1.18% of price**. With a 70%-winning 0.5R target that forces
  ``s`` above **3.4%** — a wide stop, not a scalp stop. This is why
  no current scalp cell can ever clear the fee bar: the capture is a
  fraction of a percent and the fee is fixed.

* **WR >= 70%** needs ``t`` small enough that price reaches the target
  before the stop far more often than not. That pulls ``t`` *down*,
  which shrinks ``p * t * s`` and pushes fee share *up*. The two
  targets therefore pull in opposite directions, and the question is
  whether a (stop, target) pair exists where both hold at once.

That is what the grid below measures.

HOW
---
`backtesting.geometry_sweep.sweep` replays each realized trade forward
from its own entry bar against the real 1m archive and re-derives the
outcome at every grid point. No look-ahead: nothing after the entry bar
can influence that trade's result.

SELECTANCE CAVEAT (inherited, and it matters more here than anywhere)
---------------------------------------------------------------------
The replay scores the entries the CURRENT geometry produced. A wider
stop changes which setups fire, so every number here is an **upper
bound** on what a full re-run would show. This tool changes no
threshold: it ranks shapes, a backtest round confirms. The docstring in
`backtesting/geometry_sweep.py` is the original statement of this.

WHAT IT DELIBERATELY DOES NOT DO
--------------------------------
It does not relax a confidence floor, disable a risk gate, or tune the
grid to make a number look good. The grid is fixed before the data is
read (see GRID below), and points where fewer than 80% of trades
resolve inside the horizon are excluded from ranking — the fake-optimum
failure mode already measured on 2026-10-02.

Read-only: no export, no config change, no registration.

Usage
-----
    python -X utf8 -m tools.target_geometry_sweep --cell XRPUSD_SWING
    python -X utf8 -m tools.target_geometry_sweep --cell DOGEUSD_SWING --policy taker
    python -X utf8 -m tools.target_geometry_sweep --cell XRPUSD_SWING --json
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("AEGIS_QUIET", "1")

from backtesting.geometry_sweep import (  # noqa: E402
    _Series,
    sweep,
)
from config.win_rate_policy import EVIDENCE_DISPLAY_WIN_RATE  # noqa: E402
from core.paths import DATA_DIR  # noqa: E402

# Pre-registered grid. Stops span scalp-tight to swing-wide; targets
# span sub-1R (the only way to reach a high win rate) through the
# family's current 1R+. Widening stops beyond 5% of price is not a
# trade anyone would take, so the grid stops there.
STOPS = (0.01, 0.015, 0.02, 0.03, 0.04, 0.05)
TARGETS_R = (0.4, 0.5, 0.6, 0.7, 0.8, 1.0, 1.5)
GRID = tuple((stop, target) for stop in STOPS for target in TARGETS_R)

# SWING entries can hold for hours; 1440 bars = one day of 1m candles.
HORIZON_BARS = 1440

# The operator's bar.
TARGET_WIN_RATE = EVIDENCE_DISPLAY_WIN_RATE
TARGET_FEE_SHARE = 10.0
MIN_RESOLVED_FRACTION = 0.80

POLICIES = ("taker", "maker_entry", "maker")


def fee_share_percent(fee_toll_r, win_rate, target_r):
    """Fees as a percentage of the move captured.

    Both sides are expressed in R: the toll is the round-trip fee
    converted against one R of risk, and the captured move per resolved
    trade is ``win_rate * target_r`` R. Zero capture has no defined
    share, which is reported as None rather than as 0.0 — a cell that
    never wins did not "solve" the fee problem.
    """
    captured = float(win_rate) * float(target_r)
    if captured <= 0:
        return None
    return 100.0 * float(fee_toll_r) / captured


def classify(point, target_wr=TARGET_WIN_RATE, target_fee=TARGET_FEE_SHARE):
    """Does this point clear all three bars? Returns the misses."""
    misses = []
    if not point.get("comparable"):
        misses.append(
            f"only {point.get('resolved_fraction', 0) * 100:.0f}% resolved "
            f"(need {MIN_RESOLVED_FRACTION * 100:.0f}%)"
        )
    wr = 100.0 * float(point.get("win_rate") or 0.0)
    if wr < target_wr:
        misses.append(f"WR={wr:.1f}<{target_wr:.0f}")
    share = fee_share_percent(
        point.get("fee_toll_r") or 0.0,
        point.get("win_rate") or 0.0,
        point.get("tp_r") or 1.0,
    )
    if share is None:
        misses.append("fee share undefined (no wins)")
    elif share >= target_fee:
        misses.append(f"fee={share:.1f}%>={target_fee:.0f}%")
    net = float(point.get("resolved_net_avg_r") or 0.0)
    if net <= 0:
        misses.append(f"net expectancy={net:+.3f}R<=0")
    return misses


def load_cell(cell):
    """Export path + symbol + the trades it recorded."""
    path = DATA_DIR / "backtests" / f"{cell}_latest.json"
    if not path.exists():
        raise SystemExit(
            f"no such export: {path.name} (cells are SYMBOL_MODE)"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    trades = data.get("trade_summaries") or []
    if not trades:
        raise SystemExit(f"{path.name} holds no trade_summaries to replay")
    return data, trades, path


def series_for(symbol, trades):
    """One _Series over the 1m archive for every symbol the trades name."""
    from market_data.candle_service import CandleService

    wanted = {t.get("symbol") for t in trades} or {symbol}
    out = {}
    for name in wanted:
        candles = CandleService().load(symbol=name, resolution="1m") or []
        if candles:
            out[name] = _Series(candles)
    if not out:
        raise SystemExit(
            "no 1m archive candles found — nothing to replay against"
        )
    return out


def run(cell, policies=POLICIES):
    data, trades, path = load_cell(cell)
    series_by_symbol = series_for(data.get("symbol"), trades)

    results = {}
    for policy in policies:
        results[policy] = sweep(
            trades,
            series_by_symbol,
            grid=GRID,
            policy=policy,
            horizon=HORIZON_BARS,
            min_resolved_fraction=MIN_RESOLVED_FRACTION,
        )

    hits = []
    for policy, result in results.items():
        for point in result["points"]:
            misses = classify(point)
            if not misses:
                hits.append(
                    {
                        "policy": policy,
                        "stop_fraction": point["stop_fraction"],
                        "target_r": point["tp_r"],
                        "win_rate": round(100 * point["win_rate"], 1),
                        "fee_share": round(
                            fee_share_percent(
                                point["fee_toll_r"],
                                point["win_rate"],
                                point["tp_r"],
                            ),
                            2,
                        ),
                        "net_avg_r": round(point["resolved_net_avg_r"], 4),
                        "trades": point["resolved"],
                    }
                )
    hits.sort(key=lambda h: -h["net_avg_r"])
    return {
        "cell": cell,
        "export": path.name,
        "trades": len(trades),
        "target": {
            "win_rate": TARGET_WIN_RATE,
            "fee_share": TARGET_FEE_SHARE,
            "min_resolved_fraction": MIN_RESOLVED_FRACTION,
        },
        "grid_points": len(GRID) * len(policies),
        "policies": {p: r["best"] for p, r in results.items()},
        "hits": hits,
    }


def _print(report):
    print("=" * 78)
    print(
        f"TARGET GEOMETRY SWEEP — {report['cell']} "
        f"({report['trades']} trades replayed, {report['grid_points']} "
        f"grid points)"
    )
    print("=" * 78)
    print(
        f"bar: WR>={report['target']['win_rate']:.0f}%, "
        f"fee share<{report['target']['fee_share']:.0f}%, "
        f"net expectancy>0, >=100% resolved within "
        f"{HORIZON_BARS} bars"
    )
    print()
    print("best point per fee policy (ranked by net R):")
    for policy, best in report["policies"].items():
        if not best:
            print(f"  {policy:12s}  no comparable point at all")
            continue
        share = fee_share_percent(
            best["fee_toll_r"], best["win_rate"], best["tp_r"]
        )
        print(
            f"  {policy:12s} stop={best['stop_fraction']:.2%} "
            f"target={best['tp_r']:.1f}R "
            f"WR={100 * best['win_rate']:5.1f}% "
            f"fee={'--' if share is None else f'{share:5.1f}%'} "
            f"net={best['resolved_net_avg_r']:+.3f}R "
            f"resolved={best['resolved_fraction'] * 100:.0f}%"
        )
    print()
    hits = report["hits"]
    if not hits:
        print(
            "NO GRID POINT CLEARS ALL THREE BARS.\n"
            "The 70% / <10% / positive-expectancy combination is not\n"
            "reachable by re-shaping these entries' exits alone. Next\n"
            "step is a re-run with a wider stop (which changes WHICH\n"
            "setups fire) — not a smaller bar."
        )
        return
    print(f"{len(hits)} point(s) clear all three bars:")
    for hit in hits[:12]:
        print(
            f"  {hit['policy']:12s} stop={hit['stop_fraction']:.2%} "
            f"target={hit['target_r']:.1f}R  WR={hit['win_rate']:5.1f}% "
            f"fee={hit['fee_share']:5.1f}% "
            f"net={hit['net_avg_r']:+.4f}R n={hit['trades']}"
        )
    print(
        "\nRemember the caveat: these are the entries the CURRENT\n"
        "geometry produced. Confirm with a round before trusting them."
    )


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Which exit geometry reaches 70% WR under 10% fee share?"
    )
    parser.add_argument("--cell", required=True, help="e.g. XRPUSD_SWING")
    parser.add_argument(
        "--policy",
        choices=POLICIES + ("all",),
        default="all",
        help="fee schedule to price the round trip with",
    )
    parser.add_argument("--json", action="store_true", help="machine output")
    args = parser.parse_args(argv)

    policies = POLICIES if args.policy == "all" else (args.policy,)
    report = run(args.cell, policies)
    if args.json:
        print(json.dumps(report, indent=2, sort_keys=True, default=str))
    else:
        _print(report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
