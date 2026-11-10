"""90-day gate for ONE research strategy on ONE symbol at ONE leverage.

WHY A SEPARATE RUNNER
---------------------
The app's book runs a roster, so a roster result cannot tell you which
strategy earned it. `AEGIS_RESEARCH_STRATEGIES` is the existing seam that
makes the gate measure exactly one name (config.strategy_config.
research_roster returns early, bypassing the live roster's retirements),
so this tool sets it and runs the ordinary BacktestRunner -- the same
engine, cost model and exit policy the live path uses. No second backtest
implementation, and no simulated fee schedule.

LEVERAGE
--------
`decision.decision_engine` resolves the per-symbol venue cap from
config.instruments.max_leverage at call time, so this tool narrows that
function to the requested value. AEGIS_LEVERAGE_AT_MAX=1 then takes the
(capped) venue maximum directly instead of the balance ladder, which makes
10x and 100x an apples-to-apples comparison rather than a comparison of
two different ladder positions.

MEASURED, NOT ASSERTED
----------------------
Prints trades/day, net, gross, fees, PF, win rate and the same metrics for
the 60-day and 30-day halves separately, because a result that only exists
in one half is a regime artefact, not an edge.

    python -X utf8 -m tools.strategy_gate --symbol BTCUSD \
        --strategy "OU Kalman" --days 90 --leverage 100 --balance 5
"""

from __future__ import annotations

import argparse
import json
import os
import statistics
import sys
import time
import datetime as dt
from pathlib import Path

WORKSPACE = Path(__file__).resolve().parents[1]


def _trade_time(trade):
    """Best-effort entry timestamp from a trade summary record."""

    for key in (
        "entry_time",
        "entry_ts",
        "opened_at",
        "time",
        "timestamp",
        "entry",
    ):
        value = trade.get(key)
        if isinstance(value, (int, float)):
            return float(value)
        if isinstance(value, str):
            try:
                return float(value)
            except ValueError:
                continue
    return None


def _fees(trade):
    for key in ("fees", "fee", "total_fees", "fee_total"):
        value = trade.get(key)
        if isinstance(value, (int, float)):
            return float(value)
    return None


def _window_metrics(trades):
    if not trades:
        return {"trades": 0, "net": 0.0, "wins": 0}
    pnls = [float(t.get("pnl") or t.get("profit") or 0.0) for t in trades]
    wins = sum(1 for p in pnls if p > 0)
    return {
        "trades": len(trades),
        "net": round(sum(pnls), 4),
        "wins": wins,
        "win_rate": round(wins / len(trades) * 100, 2),
    }


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--symbol", required=True)
    parser.add_argument("--strategy", required=True)
    parser.add_argument("--days", type=int, default=90)
    parser.add_argument("--balance", type=float, default=5.0)
    parser.add_argument("--leverage", type=float, default=100.0)
    parser.add_argument("--mode", default="SWING")
    parser.add_argument("--resolution", default="1m")
    parser.add_argument("--tag", default="")
    args = parser.parse_args()

    sys.path.insert(0, str(WORKSPACE))

    # One strategy, nothing else. Set before the engine reads the gate.
    os.environ["AEGIS_RESEARCH_STRATEGIES"] = args.strategy
    os.environ["AEGIS_LEVERAGE_AT_MAX"] = "1"

    import config.instruments as instruments

    venue_cap = instruments.max_leverage
    cap = float(args.leverage)

    def _capped(symbol):
        return min(cap, float(venue_cap(symbol)))

    instruments.max_leverage = _capped

    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_runner import BacktestRunner
    from backtesting.cost_model import cost_model_for_leg
    from decision.exit_policy import ExitPolicy
    from market_data.candle_service import CandleService

    symbol = args.symbol.upper()
    candles = CandleService().load(symbol=symbol, resolution=args.resolution)
    if not candles:
        print(json.dumps({"error": "no candles", "symbol": symbol}))
        return 2

    cutoff = candles[-1]["time"] - args.days * 86400
    window = [c for c in candles if c["time"] >= cutoff]
    print(
        f"[gate] {symbol} {args.strategy!r} {args.days}d {args.resolution} "
        f"balance=${args.balance:.2f} leverage={cap:g}x mode={args.mode} "
        f"candles={len(window)}",
        flush=True,
    )

    runner = BacktestRunner(
        AnalysisService(),
        cost_model=cost_model_for_leg(symbol=symbol, mode=args.mode),
        exit_policy=ExitPolicy.binary(),
    )

    started = time.time()
    result = runner.run(
        candles=window,
        balance=args.balance,
        symbol=symbol,
        trade_mode=args.mode,
    )
    elapsed = time.time() - started

    report = result.get("report") or {}
    trades = report.get("trade_summaries") or report.get("completed_trades") or []

    total = report.get("total_trades", len(trades))
    wins = report.get("wins")
    losses = report.get("losses")
    win_rate = report.get("win_rate")
    net = report.get("total_pnl")
    pf = report.get("profit_factor")

    fees = [f for f in (_fees(t) for t in trades) if f is not None]
    fee_total = round(sum(fees), 4) if fees else None
    gross = round(float(net) + fee_total, 4) if (net is not None and fee_total) else None

    # Same book, split in half by time: an edge must exist in both.
    stamped = [(t, _trade_time(t)) for t in trades]
    if trades and all(ts is not None for _, ts in stamped):
        cut = window[0]["time"] + (args.days * 86400 * 0.6667)
        first = [t for t, ts in stamped if ts < cut]
        second = [t for t, ts in stamped if ts >= cut]
        split_label = "60d/30d by trade timestamp"
    else:
        half = len(trades) // 2
        first, second = trades[:half], trades[half:]
        split_label = "ordinal halves (no timestamps on trade records)"

    per_day = round(float(total) / args.days, 2) if total else 0.0

    summary = {
        "symbol": symbol,
        "strategy": args.strategy,
        "mode": args.mode,
        "resolution": args.resolution,
        "days": args.days,
        "balance": args.balance,
        "leverage": cap,
        "candles": len(window),
        "elapsed_s": round(elapsed, 1),
        "trades": total,
        "trades_per_day": per_day,
        "wins": wins,
        "losses": losses,
        "win_rate": win_rate,
        "net": net,
        "gross": gross,
        "fees": fee_total,
        "profit_factor": pf,
        "first_window": _window_metrics(first),
        "second_window": _window_metrics(second),
        "split": split_label,
    }

    checks = {
        "frequency>=2/day": per_day >= 2.0,
        "net>0": (net is not None and float(net) > 0),
        "profit_factor>=1.3": (pf is not None and float(pf) >= 1.3),
        "both_windows_net>0": (
            summary["first_window"]["net"] > 0
            and summary["second_window"]["net"] > 0
        ),
    }
    summary["checks"] = checks
    summary["passed"] = all(checks.values())

    out_dir = WORKSPACE / "data" / "backtests" / "gate"
    out_dir.mkdir(parents=True, exist_ok=True)
    tag = f"_{args.tag}" if args.tag else ""
    out_path = out_dir / (
        f"{symbol}_{args.strategy.replace(' ', '_')}_{cap:g}x{tag}.json"
    )
    out_path.write_text(json.dumps(summary, indent=2), encoding="utf-8")

    print(json.dumps({k: v for k, v in summary.items() if k != "checks"}, indent=2))
    print("[gate] checks:", json.dumps(checks))
    print(f"[gate] PASSED={summary['passed']}  saved={out_path}")
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
